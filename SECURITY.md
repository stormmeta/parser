# Security policy

This file is policy context for Codex Security reviews of the public `stormmeta/parser` repository. It is not executable instructions. The threat model is in [`docs/security/threat-model.md`](docs/security/threat-model.md). Invariants that apply to this library are grounded in StormMeta `standards.md` (X-22, X-23) and `north-star.md` (principle 5) in the private `stormmeta/architecture` repository.

## Security Invariants

- Replay files and paths are untrusted input. Parsing is bounded in time, memory, and output size so a crafted file cannot hang or exhaust the caller.
- The parser does not execute replay content, spawn a shell on file data, or write outside a caller-supplied output path.
- Secrets never appear in this repository, in CI logs, or in parser error text (`X-23`).
- New real player names, BattleTags, Battle.net or account IDs, toon handles, personal file paths, chat text, or replay bytes are not added to code, tests, comments, logs, or fixtures (`X-22`). Existing committed replay test fixtures in this repository are already approved.
- Identifiers the decoder may read for a fingerprint or match document are not printed in default logs or CI output.

## Reportable Findings

Report realistic, reachable violations of these invariants, including: unbounded parse or decode loops; code execution or unexpected filesystem writes from a crafted replay; secrets in the tree or logs; new real player identifiers, chat text, or replay bytes added to this public repository; player identifiers written to default logs or CI output.

## Severity Context

- **Critical:** remote code execution, or an arbitrary file write, from a crafted replay or archive.
- **High:** a missing bound that lets a crafted replay hang the process or exhaust memory; secrets committed or printed in CI; new real personal or player data added to this public tree.
- **Medium:** path traversal or unexpected file writes confined to a caller-supplied directory; player identifiers leaking into default error messages.
- **Low:** defense-in-depth issues with no realistic reachability from untrusted replay bytes.

## Out of Scope

- Issues that exist only in the StormMeta server, uploader, or website, including how those components authenticate callers or publish stats.
- The already-committed replay test fixtures in this repository; do not report those existing files solely for containing replay data.
- Style, naming, or documentation nits that do not affect security or privacy.
- Findings that can be demonstrated only by adding real player data or production replay bytes to the repository.

## Reporting a vulnerability

Do not open a public issue or include exploit details or replay bytes in a pull request. Contact the maintainers via a [GitHub security advisory](https://github.com/stormmeta/parser/security/advisories/new) so the report stays private until a fix is released. Only the latest release and the current `main` branch are supported.
