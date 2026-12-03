# Storm Meta review guidelines

## Code Review Rules

Storm Meta is a Heroes of the Storm replay stats system: a desktop uploader (Nexus Link, working name; Windows and Mac at launch) watches for new replays and uploads them, the server (API + background worker) stores and processes them, the parser decodes replay files, and the website shows the stats. One developer, small user base, single droplet. Favor simple, correct, maintainable code over clever or "enterprise" patterns.

### What I care about most (in order)
1. Data model and data integrity. Are the tables/fields/types the simplest ones that correctly represent replays, matches, players and stats? Flag duplicated or derivable data, fields that can drift out of sync, missing uniqueness or foreign-key constraints, unsafe migrations (data loss, long locks, no backfill, no rollback), and anything that could double-count, drop, or corrupt a replay or its stats. Re-uploading the same replay must be safe (idempotent, deduplicated).
2. Overcomplication. Call out where we're overbuilding: unnecessary abstractions, layers, config, generic frameworks, premature optimization, or features beyond what the PR's linked issue asks for. Suggest the smaller version.
3. Correctness. Logic bugs, edge cases (empty/partial/corrupt replays, new game patches/builds, unknown heroes or maps, time zones), error handling that hides failures, and race conditions between the API and the worker or between concurrent uploads.
4. Security and privacy. Auth on every endpoint, input validation on uploaded files, path traversal, injection, secrets in code or logs, overly broad tokens or permissions in CI workflows.
5. Production readiness. Will it deploy and roll back cleanly? Are failures visible in logs? Does it keep the server, parser and uploader versions compatible?

### Storm Meta-specific rules
- Real player data: flag any NEW real player names, BattleTags, Battle.net/account IDs, toon handles, or personal file paths (like a real replay folder path) added to code, tests, comments, logs, or fixtures. Use made-up placeholders. Exception: the replay test fixtures already committed in stormmeta/parser are approved to be public; don't flag those existing files.
- Never log or expose secrets, tokens, or raw uploaded replay bytes.
- The uploader (Nexus Link, working name; Windows and Mac at launch) must never steal focus from or minimize Heroes of the Storm while the game is running. Notifications must be standard OS notifications, or suppressed while the game is running. Flag anything that opens windows, pops up dialogs, or grabs focus during play.
- The uploader should help users self-diagnose (copy-diagnostics style) rather than requiring command-line troubleshooting.
- MIN_CLIENT_VERSION (forcing uploader updates) should only be raised for truly breaking changes. Flag bumps that aren't justified.
- The server pins the parser to an exact commit with archive and wheel hashes. Flag changes that loosen the pin, skip hash checks, or let an untested parser reach production.
- CI/workflow changes: flag anything that grants broader permissions, exposes secrets to forked PRs, or runs untrusted code on a self-hosted runner.

### Repo-specific rules

- Exception, approved by the owner on 2026-12-01 for stormmeta/server#89: the `report-failure` job in `.github/workflows/propose-server-release.yml` may grant its `GITHUB_TOKEN` job-level `contents: read` and `issues: write`, and nothing else, so a failed release proposal can open or update one issue in this repository. Do not flag that grant. Flag workflow-level `issues: write`, `issues: write` on the `propose` job, and any issue permission on the server proposal App token.

### How to report
- Give every finding an ID (F1, F2, …), a severity (High / Medium / Low), the file and line, what's wrong, why it matters, and a concrete fix.
- High = breaks correctness, loses or corrupts data, security/privacy issue, or unsafe deploy/migration. Medium = real bug or risk that should be fixed before merge, or significant overcomplication. Low = nice-to-have.
- Don't comment on formatting, naming or style unless it hides a bug or makes the code genuinely hard to follow.
- Report Low findings as well as High and Medium. If you find nothing at Medium or above, say so plainly, and still list any Lows (or say there are none).
- On re-review of a new commit, say which earlier findings are resolved and which remain.

## Coding standards

These twelve rules summarize [`standards.md`](https://github.com/stormmeta/architecture/blob/main/standards.md) (private). That file's rules apply to every PR. Also see [`north-star.md`](https://github.com/stormmeta/architecture/blob/main/north-star.md) (private), [`ADR-0001`](https://github.com/stormmeta/architecture/blob/main/adr/0001-rust-stack.md) (private), and [`plan/carry-over.md`](https://github.com/stormmeta/architecture/blob/main/plan/carry-over.md) (private).

1. **No panics in non-test Rust and no `any` in TypeScript.** No `unwrap`, `expect`, `panic!`, `todo!`, indexing or slicing that can panic in non-test Rust (`RS-1`); no `any`, `!` non-null assertion or `as T` on external data in TypeScript (`TS-3`, `TS-4`).
2. **Parse at the edge, then use types.** Validate untrusted input once at the boundary into a typed value; newtypes for IDs (`X-1`, `RS-3`); no untyped JSON (`serde_json::Value`, `any`, `unknown` without a schema) in a public model (`X-2`).
3. **Typed errors, never swallowed.** `thiserror` enums in library crates; `anyhow` only at binary edges; every error is handled, returned or logged once (`X-5`, `RS-6`, `RS-7`).
4. **Files at or under about 400 lines; functions under about 80** (`X-8`, `X-9`).
5. **One source of truth.** Contract, mode, catalog and token types are generated, never hand-copied (`X-12`).
6. **Tests assert behavior** through the public API, not implementation details; a bug fix ships with a failing-first regression test; fixtures contain no real player data (`X-17` to `X-20`).
7. **No dead code and no commented-out code.** Comments say why, not what; no TODO without an issue number (`X-13` to `X-15`).
8. **SQL:** constraints in the database, parameterized queries only, migrations that do not take long locks, least-privilege roles (`SQL-1`, `SQL-3`, `SQL-7`, `SQL-9`).
9. **Security and privacy:** no secrets or player identifiers in code, tests, logs or errors; toon handles, penalties and silence status never leave the server (`X-22` to `X-24`).
10. **Dependencies are a cost.** Justify each new crate or package, commit lockfiles, `cargo deny` and the audit stay green (`X-26` to `X-28`).
11. **Small PRs.** One concern, a description that says why, CI green on the head SHA, suppressions with reasons (`X-29` to `X-32`).
12. **Do not invent.** No speculative abstraction, no feature beyond the plan step, no placeholder implementations, no made-up API or crate names; check the docs (`X-34`).

## Review and merge policy

- Codex reports findings down to Low.
- Merge only when there are no unresolved High or Medium findings at the current head SHA, and CI is green on that same SHA.
- A Low is fixed in the same PR when it takes a few minutes; otherwise it is logged on a single "low findings" issue for this repository. A Low never blocks a merge.
- Forge merges under that rule. Anything else needs Trevor's approval.

