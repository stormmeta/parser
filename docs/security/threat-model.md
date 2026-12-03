# Threat model

This describes the security reality of `stormmeta/parser`, a Python library and CLI that decodes Heroes of the Storm `.StormReplay` files. Codex Security should evaluate changes against this file and the root [`SECURITY.md`](../../SECURITY.md).

## Entry points

- The `stormmeta-parse` CLI and `python -m stormmeta_parser`, which accept one or more replay file paths.
- The library API (`parse_replay`, `fingerprint`, and related functions) called by a trusted process with a path or file bytes.
- Vendored protocol decoder code used while reading a replay archive.

This repository does not expose an HTTP upload API, website, uploader, or admin routes.

## Attacker-controlled inputs

- Untrusted `.StormReplay` files (MPQ archives plus protocol payloads), including malformed, truncated, or hostile files.
- File paths supplied on the command line or by a caller.
- Catalog and protocol tables shipped in this repository, if a change causes them to be treated as executable input.

## Trust boundaries

- Replay bytes are always untrusted, including files used in tests.
- The CLI and library run in the caller's process. A hang, crash, or unbounded allocation here is a problem for any host that parses untrusted files.
- This parser does not authenticate callers and does not publish results. Callers decide what to store or display.
- CI and release scripts may talk to GitHub; those scripts must not log secrets or player data.

## Sensitive data

- Replay files can contain player names, BattleTags, toon handles, in-game identifiers, and chat text.
- This public repository must not gain new copies of that data beyond the already approved test fixtures.
- Parse results may include identifiers needed for a fingerprint or match document; default logs and CI output must not print them.

## Privileged actions

- Decoding a caller-supplied replay and writing JSON to stdout or a caller-supplied destination.
- Release and CI automation that can open issues or publish a package. Those paths must not handle untrusted replay bytes as if they were trusted code or credentials.
