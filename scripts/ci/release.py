"""Decide and apply an automatic parser release for one green commit on main.

A release takes two green CI runs:

1. ``bump``: the commit changes shipped code since the latest ``vX.Y.Z`` tag
   and still carries that tag's version. Commit a patch bump of
   ``__version__`` on top of main and push it. CI runs on the bump commit.
2. ``tag``: the commit's version is above the latest tag and the commit has no
   tag. Create ``vX.Y.Z`` on it and publish the release.

Anything else is ``skip``. A commit counts as current when it is main, or when
main is ahead of it by Markdown-only changes, which CI does not run for.

Run ``decide`` locally to see what a commit would do; it only reads.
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
SHA = re.compile(r"^[0-9a-f]{40}$")
# Changes here alter what the server installs. Everything else (Markdown,
# tests/, .github/, scripts/, images) does not trigger a release.
SHIPPED_DIRS = ("stormmeta_parser/", "vendor/heroprotocol/")


def git(*args, cwd="."):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def changed_paths(old, new, cwd="."):
    # --no-renames lists both sides of a move, so a file leaving a shipped
    # directory still counts.
    return git("diff", "--no-renames", "--name-only", f"{old}..{new}", cwd=cwd).split()


def is_ancestor(old, new, cwd="."):
    return subprocess.run(["git", "merge-base", "--is-ancestor", old, new], cwd=cwd).returncode == 0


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


def current(sha, main, cwd="."):
    """True when main is sha, or is ahead of it by Markdown-only changes."""
    if main == sha:
        return True
    if not is_ancestor(sha, main, cwd):
        return False
    paths = changed_paths(sha, main, cwd)
    return bool(paths) and all(path.endswith(".md") for path in paths)


def decide(sha, main, cwd="."):
    """Return (action, version) for a commit: skip, bump or tag."""
    if not current(sha, main, cwd) or tags_at(sha, cwd):
        return "skip", None
    version = parse_version(git("show", f"{sha}:{INIT}", cwd=cwd))
    latest = latest_tag(cwd)
    released = tuple(int(part) for part in TAG.match(latest).groups())
    if not is_ancestor(latest, sha, cwd):
        raise ValueError(f"{latest} is not an ancestor of {sha}")
    if version > released:
        return "tag", format_version(version)
    if version < released:
        raise ValueError(f"{INIT} version {format_version(version)} is below {latest}")
    if release_worthy(changed_paths(latest, sha, cwd)):
        return "bump", format_version(bump_patch(git("show", f"{sha}:{INIT}", cwd=cwd))[1])
    return "skip", None


def remote_main(token):
    out = subprocess.run(["gh", "api", "repos/stormmeta/parser/git/ref/heads/main", "--jq", ".object.sha"],
                         check=True, capture_output=True, text=True, env={**os.environ, "GH_TOKEN": token}).stdout
    main = out.strip()
    if not SHA.match(main):
        raise ValueError("could not read the main commit")
    if subprocess.run(["git", "cat-file", "-e", f"{main}^{{commit}}"], capture_output=True).returncode:
        git("fetch", "-q", "--no-tags", "origin", main)
    return main


REMOTE = "https://github.com/stormmeta/parser.git"


def auth_env(token):
    """Git config that sends the token in a header, never in argv or the remote URL."""
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}"}


def bot_identity(token):
    slug = os.environ["APP_SLUG"]
    user = subprocess.run(["gh", "api", f"users/{slug}[bot]", "--jq", ".id"], check=True, capture_output=True,
                          text=True, env={**os.environ, "GH_TOKEN": token}).stdout.strip()
    name, email = f"{slug}[bot]", f"{user}+{slug}[bot]@users.noreply.github.com"
    return {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": name,
            "GIT_COMMITTER_EMAIL": email}


def remote_head(remote, token, cwd="."):
    out = subprocess.run(["git", "ls-remote", remote, "refs/heads/main"], cwd=cwd, check=True, capture_output=True,
                         text=True, env={**os.environ, **auth_env(token)}).stdout.split()
    return out[0] if out else ""


def apply_bump(sha, version, token, main, remote=REMOTE, cwd="."):
    """Commit the version change on top of ``main`` and push it without force.

    ``main`` is the commit the decision was re-checked against. The bump is
    its child, so the plain push is a fast-forward only while the remote main
    is still that commit. If main moved, the push is rejected, nothing is
    written, and the newer commit's own run decides. Returns True when pushed.
    """
    git("checkout", "-q", "--detach", main, cwd=cwd)
    path = Path(cwd) / INIT
    text, new = bump_patch(path.read_text())
    if format_version(new) != version:
        raise ValueError("bump differs from the decided version")
    path.write_text(text)
    numstat = git("diff", "--numstat", cwd=cwd).split("\n")
    if [line for line in numstat if line] != [f"1\t1\t{INIT}"]:
        raise ValueError("bump commit must change only the __version__ line")
    subprocess.run(["git", "commit", "-q", "-m", f"Release parser {version}", INIT], cwd=cwd, check=True,
                   env={**os.environ, **bot_identity(token)})
    push = subprocess.run(["git", "push", remote, "HEAD:refs/heads/main"], cwd=cwd, capture_output=True, text=True,
                          env={**os.environ, **auth_env(token)})
    if push.returncode:
        now = remote_head(remote, token, cwd)
        if now != main:
            print(f"main moved from {main} to {now or 'nothing'} after the check; not releasing {version}. "
                  "The newer commit's own run decides.")
            return False
        sys.stderr.write(push.stderr)
        raise SystemExit("push of the bump commit failed while main was unchanged")
    print(f"Pushed {git('rev-parse', 'HEAD', cwd=cwd).strip()} bumping {INIT} to {version} on {main}")
    return True


def apply_tag(sha, version, token):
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
    if not SHA.match(args.sha):
        cli.error("--sha must be a full commit SHA")
    if args.command == "decide":
        action, version = decide(args.sha, remote_main(os.environ["GH_TOKEN"]))
        print(json.dumps({"action": action, "version": version, "sha": args.sha}))
        if "GITHUB_OUTPUT" in os.environ:
            with open(os.environ["GITHUB_OUTPUT"], "a") as out:
                out.write(f"action={action}\nversion={version or ''}\n")
        return
    if not args.action or not args.version or not re.fullmatch(r"\d+\.\d+\.\d+", args.version):
        cli.error("apply needs --action and --version")
    token = os.environ["RELEASE_TOKEN"]
    # Re-decide against main as it is now, so a stale decision cannot write.
    # The bump is written on exactly this main and nothing newer.
    checked_main = remote_main(token)
    if decide(args.sha, checked_main) != (args.action, args.version):
        raise SystemExit("decision changed since the decide job; not releasing")
    if args.action == "bump":
        apply_bump(args.sha, args.version, token, checked_main)
    else:
        apply_tag(args.sha, args.version, token)


if __name__ == "__main__":
    sys.exit(main())
