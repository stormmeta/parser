"""Decide and apply an automatic parser release for one green commit on main.

A release takes two green CI runs:

1. ``bump``: the commit changes shipped code since the latest ``vX.Y.Z`` tag
   and still carries that tag's version. Commit a patch bump of
   ``__version__`` on top of it and push to main. CI runs on the bump commit.
2. ``tag``: the commit's version is above the latest tag and the commit has no
   tag. Create ``vX.Y.Z`` on it and publish the release.

Anything else is ``skip``. Run ``decide`` locally to see what a commit would do;
it only reads Git.
"""

import argparse
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys

INIT = "stormmeta_parser/__init__.py"
VERSION_LINE = re.compile(r'^__version__ = "(\d+)\.(\d+)\.(\d+)"$', re.M)
TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
# Changes here alter what the server installs. Everything else (Markdown,
# tests/, .github/, scripts/, images) does not trigger a release.
SHIPPED_DIRS = ("stormmeta_parser/", "vendor/heroprotocol/")


def git(*args, cwd="."):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def parse_version(text):
    found = VERSION_LINE.findall(text)
    if len(found) != 1:
        raise ValueError(f"expected one __version__ line in {INIT}")
    return tuple(int(part) for part in found[0])


def format_version(version):
    return ".".join(str(part) for part in version)


def bump_patch(text):
    major, minor, patch = parse_version(text)
    new = (major, minor, patch + 1)
    return VERSION_LINE.sub(f'__version__ = "{format_version(new)}"', text), new


def release_worthy(paths):
    return any(path == "pyproject.toml" or (path.startswith(SHIPPED_DIRS) and not path.endswith(".md"))
               for path in paths)


def tags_at(sha, cwd="."):
    return [tag for tag in git("tag", "--points-at", sha, cwd=cwd).split() if TAG.match(tag)]


def latest_tag(cwd="."):
    tags = [tag for tag in git("tag", "--list", "v*", cwd=cwd).split() if TAG.match(tag)]
    if not tags:
        raise ValueError("no vX.Y.Z release tag found")
    return max(tags, key=lambda tag: tuple(int(part) for part in TAG.match(tag).groups()))


def decide(sha, cwd="."):
    """Return (action, version) for a commit: skip, bump or tag."""
    if tags_at(sha, cwd):
        return "skip", None
    version = parse_version(git("show", f"{sha}:{INIT}", cwd=cwd))
    latest = latest_tag(cwd)
    released = tuple(int(part) for part in TAG.match(latest).groups())
    if subprocess.run(["git", "merge-base", "--is-ancestor", latest, sha], cwd=cwd).returncode:
        raise ValueError(f"{latest} is not an ancestor of {sha}")
    if version > released:
        return "tag", format_version(version)
    if version < released:
        raise ValueError(f"{INIT} version {format_version(version)} is below {latest}")
    changed = git("diff", "--name-only", f"{latest}..{sha}", cwd=cwd).split()
    if release_worthy(changed):
        return "bump", format_version(bump_patch(git("show", f"{sha}:{INIT}", cwd=cwd))[1])
    return "skip", None


def remote_main(token):
    out = subprocess.run(["gh", "api", "repos/stormmeta/parser/git/ref/heads/main", "--jq", ".object.sha"],
                         check=True, capture_output=True, text=True, env={**os.environ, "GH_TOKEN": token}).stdout
    return out.strip()


def require_current(sha, token):
    main = remote_main(token)
    if main != sha:
        raise SystemExit(f"main moved to {main}; not releasing {sha}")


def apply_bump(sha, version, token):
    """Commit the version change on sha and push it to main without force."""
    if git("rev-parse", "HEAD").strip() != sha:
        raise ValueError("checkout is not the decided commit")
    path = Path(INIT)
    text, new = bump_patch(path.read_text())
    if format_version(new) != version:
        raise ValueError("bump differs from the decided version")
    path.write_text(text)
    numstat = git("diff", "--numstat").split("\n")
    if [line for line in numstat if line] != [f"1\t1\t{INIT}"]:
        raise ValueError("bump commit must change only the __version__ line")
    slug = os.environ["APP_SLUG"]
    user = subprocess.run(["gh", "api", f"users/{slug}[bot]", "--jq", ".id"], check=True, capture_output=True,
                          text=True, env={**os.environ, "GH_TOKEN": token}).stdout.strip()
    identity = {"GIT_AUTHOR_NAME": f"{slug}[bot]", "GIT_AUTHOR_EMAIL": f"{user}+{slug}[bot]@users.noreply.github.com"}
    identity |= {"GIT_COMMITTER_NAME": identity["GIT_AUTHOR_NAME"], "GIT_COMMITTER_EMAIL": identity["GIT_AUTHOR_EMAIL"]}
    subprocess.run(["git", "commit", "-q", "-m", f"Release parser {version}", INIT], check=True,
                   env={**os.environ, **identity})
    require_current(sha, token)
    # The token goes in a header through the environment, never in argv or the remote URL.
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    auth = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}"}
    subprocess.run(["git", "push", "https://github.com/stormmeta/parser.git", "HEAD:refs/heads/main"], check=True,
                   env={**os.environ, **auth})
    print(f"Pushed {git('rev-parse', 'HEAD').strip()} bumping {INIT} to {version}")


def apply_tag(sha, version, token):
    require_current(sha, token)
    tag = f"v{version}"
    env = {**os.environ, "GH_TOKEN": token}
    existing = subprocess.run(["gh", "api", f"repos/stormmeta/parser/git/ref/tags/{tag}"], capture_output=True, env=env)
    if existing.returncode == 0:
        raise SystemExit(f"{tag} already exists; not publishing")
    subprocess.run(["gh", "release", "create", tag, "--repo", "stormmeta/parser", "--target", sha, "--title", tag,
                    "--notes", f"Automatic release of `{sha}` after green CI on main.", "--latest"],
                   check=True, env=env)
    print(f"Published {tag} at {sha}")


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("command", choices=["decide", "apply"])
    cli.add_argument("--sha", required=True)
    cli.add_argument("--action", choices=["bump", "tag"])
    cli.add_argument("--version")
    args = cli.parse_args()
    if not re.fullmatch(r"[0-9a-f]{40}", args.sha):
        cli.error("--sha must be a full commit SHA")
    if args.command == "decide":
        action, version = decide(args.sha)
        print(json.dumps({"action": action, "version": version, "sha": args.sha}))
        if "GITHUB_OUTPUT" in os.environ:
            with open(os.environ["GITHUB_OUTPUT"], "a") as out:
                out.write(f"action={action}\nversion={version or ''}\n")
        return
    if not args.action or not args.version or not re.fullmatch(r"\d+\.\d+\.\d+", args.version):
        cli.error("apply needs --action and --version")
    # Re-decide from the release job's own checkout so a stale output cannot write.
    if decide(args.sha) != (args.action, args.version):
        raise SystemExit("decision changed since the decide job; not releasing")
    token = os.environ["RELEASE_TOKEN"]
    (apply_bump if args.action == "bump" else apply_tag)(args.sha, args.version, token)


if __name__ == "__main__":
    sys.exit(main())
