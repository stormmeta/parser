"""Open or update one issue when a parser release did not reach the server.

``propose-server-release.yml`` calls this only after its propose job fails.
The issue is opened in this repository. ``GITHUB_TOKEN`` can write issues here.
The server proposal App token is minted with contents and pull-request write
on ``stormmeta/server`` only, so it cannot open a server issue.

The release tag is ``GITHUB_REF`` (``refs/tags/vX.Y.Z``). It is not read from
the checked-out commit. A tag that is not ``vX.Y.Z`` is reported by commit SHA.
An existing issue or comment counts only when ``github-actions[bot]`` wrote it.
"""

import json
import os
import re
import subprocess
import sys

SHA = re.compile(r"^[0-9a-f]{40}$")
TAG = re.compile(r"^v\d{1,8}\.\d{1,8}\.\d{1,8}$")
REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
ATTEMPT = re.compile(r"^[1-9]\d{0,3}$")
RUN_ID = re.compile(r"^[1-9]\d{0,19}$")
MARKER_PREFIX = "<!-- stormmeta-parser-release-failure:"
MARKER_SUFFIX = " -->"
REPORTER_LOGIN = "github-actions[bot]"
REPORTER_TYPE = "Bot"


def require_repo(repo):
    if not REPO.fullmatch(repo or ""):
        raise ValueError("repository must be owner/name")
    return repo


def require_token(token):
    if not isinstance(token, str) or not token or any(c.isspace() or not c.isprintable() for c in token):
        raise SystemExit("GH_TOKEN is missing or not a single token")
    return token


def release_identity(ref, sha):
    """Tag for ``refs/tags/vX.Y.Z``, otherwise the full commit SHA."""
    if not SHA.fullmatch(sha or ""):
        raise ValueError("GITHUB_SHA must be a full commit sha")
    tag = ref[len("refs/tags/"):] if (ref or "").startswith("refs/tags/") else ""
    if TAG.fullmatch(tag):
        return tag
    return sha


def issue_title(identity):
    return f"Parser release {identity} did not reach the server"


def marker(identity):
    return f"{MARKER_PREFIX}{identity}{MARKER_SUFFIX}"


def run_url(server, repo, run_id):
    repo = require_repo(repo)
    if server != "https://github.com":
        raise ValueError("GITHUB_SERVER_URL must be https://github.com")
    if not RUN_ID.fullmatch(run_id or ""):
        raise ValueError("GITHUB_RUN_ID must be digits")
    return f"https://github.com/{repo}/actions/runs/{run_id}"


def require_attempt(attempt):
    if not ATTEMPT.fullmatch(str(attempt) if attempt is not None else ""):
        raise ValueError("GITHUB_RUN_ATTEMPT must be a positive integer")
    return str(attempt)


def require_identity(identity):
    if TAG.fullmatch(identity or "") or SHA.fullmatch(identity or ""):
        return identity
    raise ValueError("release identity must be a version tag or a commit sha")


def require_run_link(url, repo):
    repo = require_repo(repo)
    expected = f"https://github.com/{repo}/actions/runs/"
    if not (url or "").startswith(expected):
        raise ValueError("run url is not a run link for this repository")
    run_id = url[len(expected):]
    if not RUN_ID.fullmatch(run_id):
        raise ValueError("run url is not a run link for this repository")
    return url


def signature(run_url, attempt):
    return f"Failed run: {run_url} (attempt {attempt})"


def issue_body(identity, sha, run_url, attempt):
    return (
        "The parser release proposal failed, so no server pull request was opened.\n"
        "\n"
        f"Release: `{identity}`\n"
        f"Commit: `{sha}`\n"
        f"{signature(run_url, attempt)}\n"
        "\n"
        f"{marker(identity)}\n"
    )


def comment_body(identity, sha, run_url, attempt):
    return (
        "The proposal workflow failed again for this release.\n"
        "\n"
        f"Release: `{identity}`\n"
        f"Commit: `{sha}`\n"
        f"{signature(run_url, attempt)}\n"
    )


def trusted(author):
    """True for issues and comments created by this workflow's ``GITHUB_TOKEN``."""
    return (
        isinstance(author, dict)
        and author.get("login") == REPORTER_LOGIN
        and author.get("type") == REPORTER_TYPE
    )


def author_from(item):
    user = item.get("user")
    if not isinstance(user, dict):
        return {"login": "", "type": ""}
    login = user.get("login")
    kind = user.get("type")
    return {
        "login": login if isinstance(login, str) else "",
        "type": kind if isinstance(kind, str) else "",
    }


def matches(issue, identity):
    if "pull_request" in issue or not trusted(issue.get("author")):
        return False
    if issue.get("title") == issue_title(identity):
        return True
    return marker(identity) in (issue.get("body") or "")


def choose_issue(issues, identity):
    """The open issue for this release, or the oldest closed one if none are open."""
    found = [issue for issue in issues if matches(issue, identity)]
    if not found:
        return None
    opened = [issue for issue in found if (issue.get("state") or "").lower() == "open"]
    return min(opened or found, key=lambda issue: issue["number"])


def already_reported(issue, comments, line):
    """True when this attempt is already on the automation's own issue.

    ``issue`` is one ``matches`` accepted, so its body belongs to
    ``github-actions[bot]``. A comment counts only when that bot wrote it.
    """
    if line in (issue.get("body") or ""):
        return True
    return any(
        trusted(comment.get("author")) and line in (comment.get("body") or "")
        for comment in comments
    )


def report(identity, sha, url, attempt, repo, github):
    """Create one issue, or comment on the one that already tracks this release.

    Returns ``created``, ``commented``, or ``unchanged`` and the issue number.
    A later attempt reopens a closed issue so the new failure is visible. The
    same attempt does not comment again and does not reopen.
    """
    identity = require_identity(identity)
    if not SHA.fullmatch(sha or ""):
        raise ValueError("GITHUB_SHA must be a full commit sha")
    attempt = require_attempt(attempt)
    repo = require_repo(repo)
    url = require_run_link(url, repo)
    line = signature(url, attempt)
    existing = choose_issue(github.list_issues(repo), identity)
    if existing is None:
        number = github.create_issue(repo, issue_title(identity), issue_body(identity, sha, url, attempt))
        return "created", number
    if already_reported(existing, [], line):
        return "unchanged", existing["number"]
    if already_reported(existing, github.list_comments(repo, existing["number"]), line):
        return "unchanged", existing["number"]
    if (existing.get("state") or "").lower() != "open":
        github.reopen_issue(repo, existing["number"])
    github.comment(repo, existing["number"], comment_body(identity, sha, url, attempt))
    return "commented", existing["number"]


def flatten_pages(payload):
    """Decode ``gh api --paginate --slurp`` output: a list of page arrays."""
    if not (payload or "").strip():
        raise ValueError("empty GitHub response")
    pages = json.loads(payload)
    if not isinstance(pages, list):
        raise ValueError("GitHub response was not a list of pages")
    items = []
    for page in pages:
        if not isinstance(page, list):
            raise ValueError("GitHub page was not a list")
        items.extend(page)
    return items


def parse_issues(payload):
    issues = []
    for item in flatten_pages(payload):
        if not isinstance(item, dict):
            raise ValueError("issue was not an object")
        if "pull_request" in item:
            continue
        number = item.get("number")
        if type(number) is not int or number < 1:
            raise ValueError("issue number missing")
        issues.append({
            "number": number,
            "title": item.get("title") or "",
            "state": item.get("state") or "",
            "body": item.get("body") or "",
            "author": author_from(item),
        })
    return issues


def parse_comments(payload):
    comments = []
    for item in flatten_pages(payload):
        if not isinstance(item, dict) or type(item.get("id")) is not int:
            raise ValueError("comment was not an object")
        comments.append({"body": item.get("body") or "", "author": author_from(item)})
    return comments


def scrub(text, token):
    if token and text:
        return text.replace(token, "***")
    return text or ""


class Gh:
    """GitHub REST calls through ``gh``. The token stays in the environment."""

    def __init__(self, token, run=None):
        self.token = require_token(token)
        self._run = run or self._invoke

    def _invoke(self, args):
        completed = subprocess.run(
            ["gh", *args],
            check=False,
            capture_output=True,
            text=True,
            env={**os.environ, "GH_TOKEN": self.token, "GH_HOST": "github.com", "GH_PROMPT_DISABLED": "1"},
        )
        if completed.returncode != 0:
            sys.stderr.write(scrub(completed.stderr, self.token))
            raise SystemExit("gh api request failed")
        return completed.stdout

    def _api(self, args):
        return self._run(["api", "--hostname", "github.com", *args])

    def list_issues(self, repo):
        repo = require_repo(repo)
        raw = self._api(["--paginate", "--slurp", f"repos/{repo}/issues?state=all&per_page=100"])
        return parse_issues(raw)

    def list_comments(self, repo, number):
        repo = require_repo(repo)
        if type(number) is not int or number < 1:
            raise ValueError("issue number must be a positive integer")
        raw = self._api(["--paginate", "--slurp", f"repos/{repo}/issues/{number}/comments?per_page=100"])
        return parse_comments(raw)

    def create_issue(self, repo, title, body):
        repo = require_repo(repo)
        raw = self._api([
            "--method", "POST", f"repos/{repo}/issues",
            "--raw-field", f"title={title}",
            "--raw-field", f"body={body}",
            "--jq", ".number",
        ])
        number = raw.strip()
        if not number.isdigit() or number.startswith("0"):
            raise SystemExit("issue was not created")
        return int(number)

    def comment(self, repo, number, body):
        repo = require_repo(repo)
        if type(number) is not int or number < 1:
            raise ValueError("issue number must be a positive integer")
        raw = self._api([
            "--method", "POST", f"repos/{repo}/issues/{number}/comments",
            "--raw-field", f"body={body}",
            "--jq", ".id",
        ])
        if not raw.strip().isdigit():
            raise SystemExit("issue comment was not created")

    def reopen_issue(self, repo, number):
        repo = require_repo(repo)
        if type(number) is not int or number < 1:
            raise ValueError("issue number must be a positive integer")
        raw = self._api([
            "--method", "PATCH", f"repos/{repo}/issues/{number}",
            "--raw-field", "state=open",
            "--jq", ".state",
        ])
        if raw.strip() != "open":
            raise SystemExit("issue did not reopen")


def main(env=None, github=None):
    env = os.environ if env is None else env
    token = require_token(env.get("GH_TOKEN", ""))
    sha = env.get("GITHUB_SHA", "")
    identity = release_identity(env.get("GITHUB_REF", ""), sha)
    repo = require_repo(env.get("GITHUB_REPOSITORY", ""))
    url = run_url(env.get("GITHUB_SERVER_URL", ""), repo, env.get("GITHUB_RUN_ID", ""))
    attempt = require_attempt(env.get("GITHUB_RUN_ATTEMPT", ""))
    client = github if github is not None else Gh(token)
    action, number = report(identity, sha, url, attempt, repo, client)
    print(f"{action} issue #{number} for {identity}: {url}")
    return action, number


if __name__ == "__main__":
    main()
