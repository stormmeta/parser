"""Exercise the release workflow locally with fixture identities (requires PyYAML, bash and jq)."""

import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import yaml


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/propose-server-release.yml"
PIN = "a" * 40
MAIN = "b" * 40
TAG = "c" * 40
API = "repos/stormmeta/parser"


def executable(path, code):
    path.write_text(f"#!{sys.executable}\n" + code)
    path.chmod(0o755)


def check():
    doc = yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)
    assert doc["on"] == {"release": {"types": ["published"]}}
    assert doc["permissions"] == {"contents": "read"}
    job = doc["jobs"]["propose"]
    assert "vars.SERVER_PARSER_PROPOSALS_ENABLED == 'true'" in job["if"]
    assert "github.repository_id == '1418064521'" in job["if"]
    assert job["environment"] == "server-parser-release" and job["runs-on"] == "ubuntu-24.04"
    preflight, mint, checkout, proposal = job["steps"]
    assert preflight["env"] == {"GH_TOKEN": "${{ github.token }}"}
    assert len(mint["uses"].split("@")[1]) == 40
    assert mint["with"] == {
        "client-id": "${{ vars.SERVER_PROPOSAL_APP_CLIENT_ID }}",
        "private-key": "${{ secrets.SERVER_PROPOSAL_APP_PRIVATE_KEY }}",
        "owner": "stormmeta", "repositories": "server",
        "permission-contents": "write", "permission-pull-requests": "write",
    }
    assert checkout["with"]["repository"] == "stormmeta/server"
    assert checkout["with"]["ref"] == "${{ env.SERVER_HELPER_SHA }}"
    assert checkout["with"]["persist-credentials"] == "false"
    assert proposal["env"]["SERVER_PROPOSAL_TOKEN"] == "${{ steps.writer.outputs.token }}"
    assert proposal["env"]["PARSER_READ_TOKEN"] == "${{ github.token }}"
    assert proposal["working-directory"] == "server"
    helper = job["env"]["SERVER_HELPER_SHA"]
    assert len(helper) == 40 and set(helper) <= set("0123456789abcdef")

    event = {"repository": {"id": 1418064521, "full_name": "stormmeta/parser"}, "action": "published",
             "release": {"id": 7, "tag_name": "v1", "published_at": "2026-01-01", "draft": False, "prerelease": False}}
    responses = {
        API + "/releases": [{"id": 7}], API + "/git/ref/heads/main": {"object": {"sha": MAIN}},
        API + "/releases/latest": {"id": 7}, API + "/git/ref/tags/v1": {"object": {"type": "tag", "sha": TAG}},
        API + "/git/tags/" + TAG: {"object": {"type": "commit", "sha": PIN}},
        API + f"/compare/{PIN}...{MAIN}": {"merge_base_commit": {"sha": PIN}},
        "repos/stormmeta/server/git/ref/heads/main": {"object": {"sha": helper}},
        "repos/stormmeta/server/pulls?state=open&per_page=1": [],
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        executable(root / "gh", """import json, os, subprocess, sys
command, path, flag, query = sys.argv[1:]
assert command == 'api' and flag == '--jq'
assert os.environ['GH_TOKEN'] == ('parser-fixture' if path.startswith('repos/stormmeta/parser/') else 'server-fixture')
data = json.load(open(os.environ['RESPONSES']))[path]
if data is None: sys.exit(1)
sys.exit(subprocess.run(['jq', '-cer', query], input=json.dumps(data), text=True).returncode)
""")
        executable(root / "git", """import os, sys
assert sys.argv[1:] == ['rev-parse', 'HEAD']
print(os.environ['FIXTURE_HEAD'])
""")
        executable(root / "python3", """import json, os, sys
assert os.environ['PARSER_READ_TOKEN'] == 'parser-fixture' and os.environ['SERVER_PROPOSAL_TOKEN'] == 'server-fixture'
with open(os.environ['ARGV'], 'w') as out: json.dump(sys.argv[1:], out)
""")
        # Deliberately construct an empty-credential environment.
        env = {"PATH": str(root) + ":" + os.environ["PATH"], "GITHUB_REF": "refs/tags/v1",
               "GITHUB_SHA": PIN, "GITHUB_EVENT_PATH": str(root / "event"), "GITHUB_OUTPUT": str(root / "output"),
               "GH_TOKEN": "parser-fixture", "RESPONSES": str(root / "responses")}
        for case in ("valid", "fork", "draft", "prerelease", "wrong ref", "stale event", "moved tag", "diverged", "no release", "denied reader"):
            payload, api, variables = copy.deepcopy(event), copy.deepcopy(responses), env.copy()
            if case == "fork":
                payload["repository"]["id"] = 1
            elif case in ("draft", "prerelease"):
                payload["release"][case] = True
            elif case == "wrong ref":
                variables["GITHUB_REF"] = "refs/heads/main"
            elif case == "stale event":
                api[API + "/releases/latest"]["id"] = 8
            elif case == "moved tag":
                api[API + "/git/tags/" + TAG]["object"]["sha"] = MAIN
            elif case == "diverged":
                api[API + f"/compare/{PIN}...{MAIN}"]["merge_base_commit"]["sha"] = MAIN
            elif case == "no release":
                api[API + "/releases"] = []
                api[API + "/releases/latest"] = None
            elif case == "denied reader":
                api[API + "/releases"] = None
            (root / "responses").write_text(json.dumps(api))
            (root / "event").write_text(json.dumps(payload))
            (root / "output").write_text("")
            run = subprocess.run(["bash", "-c", preflight["run"]], env=variables, capture_output=True, text=True)
            assert (run.returncode == 0) == (case == "valid"), (case, run.stderr)
            assert (root / "output").read_text() == ("id=7\n" if case == "valid" else "")
            if case == "no release":
                assert "first page 0 releases" in run.stdout
            print("PASS", case)
        (root / "responses").write_text(json.dumps(responses))
        del env["GH_TOKEN"]
        env.update(SERVER_HELPER_SHA=helper, RELEASE_ID="7", PARSER_READ_TOKEN="parser-fixture",
                   SERVER_PROPOSAL_TOKEN="server-fixture", ARGV=str(root / "argv"), FIXTURE_HEAD=MAIN)
        assert subprocess.run(["bash", "-c", proposal["run"]], env=env).returncode != 0
        assert not (root / "argv").exists()
        env["FIXTURE_HEAD"] = helper
        subprocess.run(["bash", "-c", proposal["run"]], env=env, check=True, stdout=subprocess.DEVNULL)
        assert json.loads((root / "argv").read_text()) == [
            "-m", "scripts.ci.propose_parser_release", "--release-id", "7", "--parser-sha", PIN, "--propose",
        ]
        print("PASS wrong server checkout denied; exact helper and arguments accepted")


if __name__ == "__main__":
    check()
