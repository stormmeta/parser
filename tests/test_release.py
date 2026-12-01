"""Release decisions for scripts/ci/release.py, checked against real Git repositories."""

import importlib.util
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/ci/release.py"
# The server's wheel build runs tests/ against the installed wheels with only
# tests/ and stormmeta_parser/data mounted. The release script is not shipped,
# so these checks run only in a full checkout.
if not SCRIPT.is_file():
    pytest.skip("scripts/ci/release.py is not in this tree", allow_module_level=True)
spec = importlib.util.spec_from_file_location("release", SCRIPT)
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

INIT = '"""Parser."""\n\n__all__ = []\n\n__version__ = "{}"\n'


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def commit(repo, files, message="change"):
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    commit(tmp_path, {release.INIT: INIT.format("0.1.0"), "pyproject.toml": "[project]\n", "README.md": "x\n"})
    git(tmp_path, "tag", "v0.1.0")
    return tmp_path


@pytest.mark.parametrize("files", [
    {"README.md": "docs\n"},
    {"AGENTS.md": "rules\n"},
    {"stormmeta_parser/NOTES.md": "notes\n"},
    {"tests/test_new.py": "def test(): pass\n"},
    {".github/workflows/ci.yml": "name: CI\n"},
    {"scripts/ci/tool.py": "print()\n"},
])
def test_non_shipped_changes_skip(repo, files):
    sha = commit(repo, files)
    assert release.decide(sha, sha, cwd=repo) == ("skip", None)


@pytest.mark.parametrize("files", [
    {"stormmeta_parser/parse.py": "x = 1\n"},
    {"stormmeta_parser/data/maps.json": "{}\n"},
    {"vendor/heroprotocol/heroprotocol/versions/__init__.py": "x = 1\n"},
    {"pyproject.toml": "[project]\nname = 'x'\n"},
])
def test_shipped_change_bumps_patch(repo, files):
    sha = commit(repo, files)
    assert release.decide(sha, sha, cwd=repo) == ("bump", "0.1.1")


def test_mixed_change_bumps(repo):
    sha = commit(repo, {"tests/test_new.py": "\n", "stormmeta_parser/parse.py": "x = 2\n"})
    assert release.decide(sha, sha, cwd=repo)[0] == "bump"


def test_bumped_commit_is_tagged_not_bumped_again(repo):
    commit(repo, {"stormmeta_parser/parse.py": "x = 1\n"})
    sha = commit(repo, {release.INIT: INIT.format("0.1.1")}, "Release parser 0.1.1")
    assert release.decide(sha, sha, cwd=repo) == ("tag", "0.1.1")


def test_tagged_commit_skips(repo):
    commit(repo, {"stormmeta_parser/parse.py": "x = 1\n"})
    sha = commit(repo, {release.INIT: INIT.format("0.1.1")})
    git(repo, "tag", "v0.1.1")
    assert release.decide(sha, sha, cwd=repo) == ("skip", None)
    tagged = git(repo, "rev-parse", "v0.1.0")
    assert release.decide(tagged, tagged, cwd=repo) == ("skip", None)


def test_latest_tag_uses_numeric_order(repo):
    commit(repo, {release.INIT: INIT.format("0.1.9")})
    git(repo, "tag", "v0.1.9")
    sha = commit(repo, {release.INIT: INIT.format("0.1.10")})
    git(repo, "tag", "v0.1.10")
    assert release.latest_tag(cwd=repo) == "v0.1.10"
    later = commit(repo, {"stormmeta_parser/parse.py": "x = 1\n"})
    assert release.decide(later, later, cwd=repo) == ("bump", "0.1.11")
    assert sha


def test_version_below_latest_tag_fails(repo):
    sha = commit(repo, {release.INIT: INIT.format("0.0.9")})
    with pytest.raises(ValueError, match="below"):
        release.decide(sha, sha, cwd=repo)


def test_commit_not_descended_from_latest_tag_fails(repo):
    git(repo, "checkout", "-q", "--orphan", "other")
    sha = commit(repo, {release.INIT: INIT.format("0.2.0")})
    with pytest.raises(ValueError, match="not an ancestor"):
        release.decide(sha, sha, cwd=repo)


def test_bump_changes_only_the_version_line():
    text = INIT.format("1.2.3")
    new_text, version = release.bump_patch(text)
    assert version == (1, 2, 4)
    assert new_text == INIT.format("1.2.4")


def test_version_line_must_be_unique():
    with pytest.raises(ValueError):
        release.parse_version('__version__ = "1.0.0"\n__version__ = "1.0.1"\n')
    with pytest.raises(ValueError):
        release.parse_version("no version here\n")


def test_package_version_has_one_source():
    pyproject = (ROOT / "pyproject.toml").read_text()
    assert 'dynamic = ["version"]' in pyproject
    assert 'version = { attr = "stormmeta_parser.__version__" }' in pyproject
    assert "\nversion =" not in pyproject.split("[tool.setuptools.dynamic]")[0]
    release.parse_version((ROOT / release.INIT).read_text())


def test_move_out_of_shipped_directory_bumps(repo):
    commit(repo, {"stormmeta_parser/helper.py": "x = 1\n"})
    git(repo, "tag", "-f", "v0.1.0")
    (repo / "scripts").mkdir()
    git(repo, "mv", "stormmeta_parser/helper.py", "scripts/helper.py")
    sha = commit(repo, {})
    assert release.decide(sha, sha, cwd=repo) == ("bump", "0.1.1")


def test_markdown_only_commits_after_green_commit_keep_it_current(repo):
    commit(repo, {"stormmeta_parser/parse.py": "x = 1\n"})
    bumped = commit(repo, {release.INIT: INIT.format("0.1.1")})
    main = commit(repo, {"README.md": "newer docs\n"})
    assert release.decide(bumped, main, cwd=repo) == ("tag", "0.1.1")


def test_code_commit_after_green_commit_makes_it_stale(repo):
    green = commit(repo, {"stormmeta_parser/parse.py": "x = 1\n"})
    main = commit(repo, {"stormmeta_parser/parse.py": "x = 2\n"})
    assert release.decide(green, main, cwd=repo) == ("skip", None)
    assert release.decide(main, main, cwd=repo) == ("bump", "0.1.1")


def test_commit_not_on_main_is_stale(repo):
    base = git(repo, "rev-parse", "HEAD")
    main = commit(repo, {"README.md": "docs\n"})
    git(repo, "checkout", "-q", base)
    side = commit(repo, {"stormmeta_parser/parse.py": "x = 1\n"})
    assert release.decide(side, main, cwd=repo) == ("skip", None)
