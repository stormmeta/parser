# Storm Meta review guidelines

## Code Review Rules

Storm Meta is a Heroes of the Storm replay stats system: a Windows uploader watches for new replays and uploads them, the server (API + background worker) stores and processes them, the parser decodes replay files, and the website shows the stats. One developer, small user base, single droplet. Favor simple, correct, maintainable code over clever or "enterprise" patterns.

### What I care about most (in order)
1. Data model and data integrity. Are the tables/fields/types the simplest ones that correctly represent replays, matches, players and stats? Flag duplicated or derivable data, fields that can drift out of sync, missing uniqueness or foreign-key constraints, unsafe migrations (data loss, long locks, no backfill, no rollback), and anything that could double-count, drop, or corrupt a replay or its stats. Re-uploading the same replay must be safe (idempotent, deduplicated).
2. Overcomplication. Call out where we're overbuilding: unnecessary abstractions, layers, config, generic frameworks, premature optimization, or features beyond what the PR's linked issue asks for. Suggest the smaller version.
3. Correctness. Logic bugs, edge cases (empty/partial/corrupt replays, new game patches/builds, unknown heroes or maps, time zones), error handling that hides failures, and race conditions between the API and the worker or between concurrent uploads.
4. Security and privacy. Auth on every endpoint, input validation on uploaded files, path traversal, injection, secrets in code or logs, overly broad tokens or permissions in CI workflows.
5. Production readiness. Will it deploy and roll back cleanly? Are failures visible in logs? Does it keep the server, parser and uploader versions compatible?

### Storm Meta-specific rules
- Real player data: flag any NEW real player names, BattleTags, Battle.net/account IDs, toon handles, or personal file paths (like a real replay folder path) added to code, tests, comments, logs, or fixtures. Use made-up placeholders. Exception: the replay test fixtures already committed in stormmeta/parser are approved to be public; don't flag those existing files.
- Never log or expose secrets, tokens, or raw uploaded replay bytes.
- The uploader must never steal focus from or minimize Heroes of the Storm. Notifications must be standard Windows notifications or suppressed while the game is running. Flag anything that opens windows, pops up dialogs, or grabs focus during play.
- The uploader should help users self-diagnose (copy-diagnostics style) rather than requiring command-line troubleshooting.
- MIN_CLIENT_VERSION (forcing uploader updates) should only be raised for truly breaking changes. Flag bumps that aren't justified.
- The server pins the parser to an exact commit with archive and wheel hashes. Flag changes that loosen the pin, skip hash checks, or let an untested parser reach production.
- CI/workflow changes: flag anything that grants broader permissions, exposes secrets to forked PRs, or runs untrusted code on a self-hosted runner. Exception, approved by the owner on 2026-12-01 for stormmeta/server#89: the `report-failure` job in `.github/workflows/propose-server-release.yml` may grant its `GITHUB_TOKEN` job-level `contents: read` and `issues: write`, and nothing else, so a failed release proposal can open or update one issue in this repository. Do not flag that grant. Flag workflow-level `issues: write`, `issues: write` on the `propose` job, and any issue permission on the server proposal App token.

### How to report
- Give every finding an ID (F1, F2, …), a severity (High / Medium / Low), the file and line, what's wrong, why it matters, and a concrete fix.
- High = breaks correctness, loses or corrupts data, security/privacy issue, or unsafe deploy/migration. Medium = real bug or risk that should be fixed before merge, or significant overcomplication. Low = nice-to-have.
- Don't comment on formatting, naming or style unless it hides a bug or makes the code genuinely hard to follow.
- If you find nothing at Medium or above, say so plainly.
- On re-review of a new commit, say which earlier findings are resolved and which remain.
