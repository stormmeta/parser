"""Failure reporting for scripts/ci/report_release_failure.py, and the workflow gate."""

import importlib.util
from pathlib import Path
import subprocess

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
spec = importlib.util.spec_from_file_location("report_release_failure", HERE / "report_release_failure.py")
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)

SHA = "a" * 40
OTHER = "b" * 40
REPO = "stormmeta/parser"
URL = f"https://github.com/{REPO}/actions/runs/4242"
WORKFLOW = (ROOT / ".github/workflows/propose-server-release.yml").read_text()
TOKEN = "ghp_testtokenvalue"
BOT = {"login": "github-actions[bot]", "type": "Bot"}


class FakeGitHub:
    def __init__(self, issues=None, comments=None):
        self.issues = [dict(issue) for issue in (issues or [])]
        self.comments = {number: [dict(comment) for comment in items] for number, items in (comments or {}).items()}
        self.calls = []

    def list_issues(self, repo):
        self.calls.append(("list_issues", repo))
        return [dict(issue) for issue in self.issues]

    def list_comments(self, repo, number):
        self.calls.append(("list_comments", repo, number))
        return [dict(comment) for comment in self.comments.get(number, [])]

    def create_issue(self, repo, title, body):
        self.calls.append(("create_issue", repo, title, body))
        number = max((issue["number"] for issue in self.issues), default=0) + 1
        self.issues.append({
            "number": number,
            "title": title,
            "state": "open",
            "body": body,
            "author": dict(BOT),
        })
        return number

    def comment(self, repo, number, body):
        self.calls.append(("comment", repo, number, body))
        self.comments.setdefault(number, []).append({"body": body, "author": dict(BOT)})

    def reopen_issue(self, repo, number):
        self.calls.append(("reopen", repo, number))
        for issue in self.issues:
            if issue["number"] == number:
                issue["state"] = "open"


def filed(identity=f"v0.1.7", sha=SHA, url=URL, attempt="1", repo=REPO, **kwargs):
    github = kwargs.pop("github", None) or FakeGitHub()
    action, number = report.report(identity, sha, url, attempt, repo, github)
    return action, number, github


def job_block(name):
    lines = WORKFLOW.splitlines()
    start = next(i for i, line in enumerate(lines) if line == f"  {name}:")
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("  ") and not lines[i].startswith("   ") and lines[i].strip():
            end = i
            break
    return "\n".join(lines[start:end])


def step_names(block):
    return [line.split("name:", 1)[1].strip() for line in block.splitlines() if line.strip().startswith("- name:")]


def steps(block):
    found = []
    current = None
    for line in block.splitlines():
        if line.startswith("      - name:"):
            current = {"name": line.split(":", 1)[1].strip(), "lines": []}
            found.append(current)
        elif current is not None:
            current["lines"].append(line)
    return found


def test_version_tag_is_the_release_identity():
    assert report.release_identity("refs/tags/v0.1.7", SHA) == "v0.1.7"
    assert report.issue_title("v0.1.7") == "Parser release v0.1.7 did not reach the server"


@pytest.mark.parametrize("ref", [
    "refs/tags/v1.2.3;curl",
    "refs/tags/v1.2.3\nrm",
    "refs/tags/$(touch pwned)",
    "refs/tags/v1.2",
    "refs/heads/main",
    "",
])
def test_unsafe_or_non_version_ref_uses_the_commit(ref):
    assert report.release_identity(ref, SHA) == SHA
    assert report.issue_title(SHA) == f"Parser release {SHA} did not reach the server"


def test_short_sha_is_rejected():
    with pytest.raises(ValueError, match="full commit sha"):
        report.release_identity("refs/tags/v0.1.7", "abc")


def test_first_failure_opens_one_issue_with_the_run_link():
    action, number, github = filed()
    assert (action, number) == ("created", 1)
    body = github.issues[0]["body"]
    assert github.issues[0]["title"] == "Parser release v0.1.7 did not reach the server"
    assert URL in body
    assert "attempt 1" in body
    assert report.marker("v0.1.7") in body
    assert [call[0] for call in github.calls] == ["list_issues", "create_issue"]


def test_same_attempt_does_not_open_or_comment_again():
    _, _, github = filed()
    action, number, github = filed(github=github)
    assert (action, number) == ("unchanged", 1)
    assert len(github.issues) == 1
    assert github.comments == {}


def test_a_later_attempt_comments_on_the_same_issue():
    _, _, github = filed()
    action, number, github = filed(attempt="2", github=github)
    assert (action, number) == ("commented", 1)
    assert len(github.issues) == 1
    assert URL in github.comments[1][0]["body"]
    assert "attempt 2" in github.comments[1][0]["body"]
    again, _number, github = filed(attempt="2", github=github)
    assert again == "unchanged"
    assert len(github.comments[1]) == 1


def test_a_closed_issue_is_reopened_instead_of_duplicated():
    github = FakeGitHub([{
        "number": 7,
        "title": report.issue_title("v0.1.7"),
        "state": "closed",
        "body": "old\n",
        "author": dict(BOT),
    }])
    action, number, github = filed(attempt="2", github=github)
    assert (action, number) == ("commented", 7)
    assert [call[0] for call in github.calls] == ["list_issues", "list_comments", "reopen", "comment"]
    assert len(github.issues) == 1
    assert github.issues[0]["state"] == "open"


def test_same_attempt_on_a_closed_issue_is_left_closed():
    body = report.issue_body("v0.1.7", SHA, URL, "1")
    github = FakeGitHub([{
        "number": 7,
        "title": report.issue_title("v0.1.7"),
        "state": "closed",
        "body": body,
        "author": dict(BOT),
    }])
    action, number, github = filed(github=github)
    assert (action, number) == ("unchanged", 7)
    assert "reopen" not in [call[0] for call in github.calls]
    assert github.issues[0]["state"] == "closed"


def test_open_issue_wins_over_an_older_closed_one():
    github = FakeGitHub([
        {"number": 3, "title": report.issue_title("v0.1.7"), "state": "closed", "body": "old\n", "author": dict(BOT)},
        {"number": 9, "title": "renamed", "state": "open", "body": report.marker("v0.1.7") + "\n", "author": dict(BOT)},
    ])
    action, number, github = filed(attempt="3", github=github)
    assert (action, number) == ("commented", 9)
    assert "reopen" not in [call[0] for call in github.calls]


def test_pull_request_with_the_same_title_is_ignored():
    github = FakeGitHub([{
        "number": 4,
        "title": report.issue_title("v0.1.7"),
        "state": "open",
        "body": "",
        "pull_request": {"url": "https://github.com/stormmeta/parser/pull/4"},
    }])
    action, number, github = filed(github=github)
    assert (action, number) == ("created", 5)
    assert github.issues[1]["title"] == report.issue_title("v0.1.7")


@pytest.mark.parametrize("author", [
    {"login": "someone", "type": "User"},
    {"login": "github-actions[bot]", "type": "User"},
    {"login": "other[bot]", "type": "Bot"},
    {"login": "", "type": ""},
])
def test_untrusted_issue_does_not_suppress_the_report(author):
    github = FakeGitHub([{
        "number": 4,
        "title": report.issue_title("v0.1.7"),
        "state": "closed",
        "body": report.issue_body("v0.1.7", SHA, URL, "1"),
        "author": author,
    }])
    action, number, github = filed(github=github)
    assert (action, number) == ("created", 5)
    assert github.issues[0]["state"] == "closed"
    assert "reopen" not in [call[0] for call in github.calls]


def test_untrusted_comment_does_not_count_as_already_reported():
    github = FakeGitHub(
        [{
            "number": 7,
            "title": report.issue_title("v0.1.7"),
            "state": "open",
            "body": "old\n",
            "author": dict(BOT),
        }],
        comments={7: [{
            "body": report.signature(URL, "2"),
            "author": {"login": "someone", "type": "User"},
        }]},
    )
    action, number, github = filed(attempt="2", github=github)
    assert (action, number) == ("commented", 7)
    assert len(github.comments[7]) == 2


def test_a_different_release_opens_its_own_issue():
    _, _, github = filed()
    action, number, github = filed(identity="v0.1.8", sha=OTHER, github=github)
    assert (action, number) == ("created", 2)
    assert [issue["title"] for issue in github.issues] == [
        "Parser release v0.1.7 did not reach the server",
        "Parser release v0.1.8 did not reach the server",
    ]


def test_edited_title_still_matches_the_marker():
    github = FakeGitHub([{
        "number": 5,
        "title": "renamed by hand",
        "state": "open",
        "body": report.issue_body("v0.1.7", SHA, URL, "1"),
        "author": dict(BOT),
    }])
    action, number, _github = filed(attempt="4", github=github)
    assert (action, number) == ("commented", 5)


@pytest.mark.parametrize("url,attempt,repo", [
    (URL + "\n", "1", REPO),
    ("https://example.com/actions/runs/1", "1", REPO),
    (URL, "0", REPO),
    (URL, "1\n2", REPO),
    (URL, "1", "stormmeta/parser/../../other"),
    (f"https://github.com/other/parser/actions/runs/4242", "1", REPO),
])
def test_rejects_unsafe_link_attempt_or_repository(url, attempt, repo):
    with pytest.raises(ValueError):
        report.report("v0.1.7", SHA, url, attempt, repo, FakeGitHub())


def test_issue_pages_drop_pull_requests_and_flatten():
    payload = json_pages([
        [{"number": 1, "title": "Issue", "state": "open", "body": None,
          "user": {"login": "github-actions[bot]", "type": "Bot", "id": 41898282}},
         {"number": 2, "title": "PR", "state": "open", "body": "", "pull_request": {}}],
        [{"number": 3, "title": "Later", "state": "closed", "body": "x",
          "user": {"login": "someone", "type": "User"}}],
    ])
    assert report.parse_issues(payload) == [
        {"number": 1, "title": "Issue", "state": "open", "body": "", "author": dict(BOT)},
        {"number": 3, "title": "Later", "state": "closed", "body": "x",
         "author": {"login": "someone", "type": "User"}},
    ]
    assert report.parse_comments(json_pages([[
        {"id": 9, "body": "note", "user": {"login": "github-actions[bot]", "type": "Bot"}},
    ]])) == [{"body": "note", "author": dict(BOT)}]


def json_pages(pages):
    import json
    return json.dumps(pages)


def test_gh_commands_keep_the_token_out_of_argv():
    seen = []

    def run(args):
        seen.append(args)
        if "issues?" in args[-1] or args[-1].endswith("/comments?per_page=100"):
            return "[[]]"
        if "--jq" in args and args[args.index("--jq") + 1] == ".number":
            return "8\n"
        if "--jq" in args and args[args.index("--jq") + 1] == ".id":
            return "99\n"
        return "open\n"

    client = report.Gh(TOKEN, run=run)
    assert client.list_issues(REPO) == []
    assert client.create_issue(REPO, "title", "body line\n") == 8
    client.comment(REPO, 8, "again")
    client.reopen_issue(REPO, 8)
    for args in seen:
        assert TOKEN not in args
        assert args[:3] == ["api", "--hostname", "github.com"]
        assert "--raw-field" in args or "--paginate" in args
        assert "--field" not in args
    with pytest.raises(ValueError):
        client.list_issues("not a repo")


def test_failed_gh_scrubs_the_token(monkeypatch, capsys):
    def fake_run(cmd, **kwargs):
        assert TOKEN not in cmd
        assert kwargs["env"]["GH_TOKEN"] == TOKEN

        class Completed:
            returncode = 1
            stdout = ""
            stderr = f"authentication failed for {TOKEN}\n"

        return Completed()

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(SystemExit, match="gh api request failed"):
        report.Gh(TOKEN).list_issues(REPO)
    captured = capsys.readouterr()
    assert TOKEN not in captured.err
    assert TOKEN not in captured.out
    assert "***" in captured.err


def env():
    return {
        "GH_TOKEN": TOKEN,
        "GITHUB_SHA": SHA,
        "GITHUB_REF": "refs/tags/v0.1.7",
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_RUN_ID": "4242",
        "GITHUB_RUN_ATTEMPT": "1",
    }


def test_main_reports_once_and_does_not_print_the_token(capsys):
    github = FakeGitHub()
    assert report.main(env(), github) == ("created", 1)
    assert report.main(env(), github) == ("unchanged", 1)
    output = capsys.readouterr().out
    assert TOKEN not in output
    assert f"created issue #1 for v0.1.7: {URL}" in output
    assert f"unchanged issue #1 for v0.1.7: {URL}" in output


def test_main_requires_a_token():
    values = env()
    values["GH_TOKEN"] = ""
    with pytest.raises(SystemExit, match="GH_TOKEN"):
        report.main(values, FakeGitHub())


def report_job_runs(propose_result, repository_ok=True):
    """Job condition used by report-failure.

    failure() is true when an ancestor job failed. propose is the only
    ancestor, so the job runs only when propose itself failed and this is the
    stormmeta/parser repository. A new job's own status is success until one
    of its steps fails, so the reporting step must not use a step-level
    failure() or Actions would skip it.
    """
    ancestor_failed = propose_result == "failure"
    return ancestor_failed and propose_result == "failure" and repository_ok


@pytest.mark.parametrize("result,runs", [
    ("failure", True),
    ("success", False),
    ("skipped", False),
    ("cancelled", False),
])
def test_failure_condition_reaches_the_report_only_when_propose_failed(result, runs):
    block = job_block("report-failure")
    assert "if: failure() && needs.propose.result == 'failure' && github.repository_id == '1418064521'" in block
    assert "needs: propose" in block
    assert report_job_runs(result) is runs
    assert report_job_runs(result, repository_ok=False) is False


def test_reporter_is_checked_out_at_the_workflow_commit():
    checkout = steps(job_block("report-failure"))[0]
    assert checkout["name"] == "Check out the failure reporter"
    joined = "\n".join(checkout["lines"])
    assert "ref: ${{ github.workflow_sha }}" in joined
    assert "github.sha" not in joined
    assert "github.ref" not in joined


def test_reporting_step_runs_whenever_the_failure_job_runs():
    reporting = steps(job_block("report-failure"))[1]
    assert reporting["name"] == "Open or comment on one tracking issue"
    assert not any(line.strip().startswith("if:") for line in reporting["lines"])
    assert any(line.strip() == "run: python3 scripts/ci/report_release_failure.py" for line in reporting["lines"])
    assert report_job_runs("failure") is True


def test_propose_job_and_app_token_are_unchanged():
    propose = job_block("propose")
    assert "permissions:" not in propose
    assert "issues:" not in propose
    assert step_names(propose) == [
        "Issue a short-lived server-only proposal token",
        "Check out the immutable server proposal command",
        "Propose one draft server PR",
    ]
    assert "permission-contents: write" in WORKFLOW
    assert "permission-pull-requests: write" in WORKFLOW
    assert "permission-issues" not in WORKFLOW
    head = WORKFLOW.split("jobs:", 1)[0]
    assert "issues:" not in head
    assert "contents: read" in head


def test_report_job_permissions_are_only_contents_read_and_issues_write():
    perms = job_block("report-failure").split("permissions:", 1)[1].split("runs-on:", 1)[0]
    assert perms.strip() == "contents: read\n      issues: write"
    assert WORKFLOW.count("issues: write") == 1


def test_issue_write_is_the_approved_policy_exception():
    policy = (ROOT / "AGENTS.md").read_text()
    assert "flag anything that grants broader permissions" in policy
    exception = policy.split("Exception, approved by the owner on 2026-12-01", 1)[1]
    assert "stormmeta/server#89" in exception
    assert "`report-failure` job" in exception
    assert "job-level `contents: read` and `issues: write`, and nothing else" in exception
    assert "Do not flag that grant." in exception
    assert "Flag workflow-level `issues: write`" in exception


def test_run_scripts_do_not_interpolate_github_expressions():
    for line in WORKFLOW.splitlines():
        stripped = line.strip()
        if stripped.startswith("run:"):
            assert "${{" not in stripped
    report_step = "\n".join(steps(job_block("report-failure"))[1]["lines"])
    assert "github.event.release" not in report_step
    assert "GH_TOKEN: ${{ github.token }}" in report_step
