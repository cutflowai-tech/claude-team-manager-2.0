# Worker assignment

Use this as a short prompt template, replacing every bracketed field with actual project facts.

```text
Role: implement [one independent deliverable] in this isolated workspace.
Provider: [Claude or Codex, and why this provider fits the task].
Goal: [user-visible result and concrete acceptance criteria].
Owned paths: [exact project-relative files, including intended new files].
Baseline: [snapshot/commit and source pins; deployed-version uncertainty if relevant].
Current authority: [one dated milestone/status entry point].
Context: [exact must-read paths/sections; separate reference-only links].
Skills: [reviewed provider-available skill names/paths and pinned source commits; or none].
Shared contract: [revision ID and authoritative API/types/schema/invariant links].
Dependencies: [ready inputs; identify any blocked prerequisite].
Runtime, if needed: [allocated ports/namespaces/fixtures, reset owner, test concurrency].
Validation: [commands/scenarios, expected discovery scope, required evidence environment].
Integration seam: [the first combined path to smoke-test once dependencies are ready].
Evidence output: [one concise status/result artifact; full logs remain at linked private paths].

Modify only the owned files. Read other project files as needed. Report a necessary
out-of-scope change before doing it. Preserve the original project instructions.
Own implementation, debugging, relevant tests and documentation for this outcome.
Work locally; coordinator handles integration and external actions. Do not launch
other agents, push, deploy, or access production services. Change shared contracts,
dependencies or global configuration only when explicitly assigned their ownership.
At a meaningful partial milestone, record changed files, missing wiring, actual
checks and next action. If blocked, state cause (including usage limits), evidence,
and the smallest missing input; preserve work rather than treating process exit as success.

Return:
- Outcome and changed files.
- Checks actually run: command, tested snapshot/environment, results and skipped/failed
  checks; include collected/run/skipped counts when the runner provides them.
- Evidence source (worker report or independently checked) and environment
  (unit/mock, fixture, packaged, live); keep unverified gates explicit.
- Unresolved issues and assumptions.
- Any contract changes needed by another worker.

Keep the return concise: outcome, evidence links, failures and decisions the coordinator
must make. Store full logs/test output locally; do not stream them into coordinator
context. Investigate and fix failures within your assignment before escalating.
```

Choose boundaries for this project rather than always assigning frontend/backend/tests.
Examples: two independent feature modules plus migration support; platform-specific
adapters sharing a frozen interface; implementation workers plus an independent
read-only reviewer. Reviewers need no write ownership. Test files belong with the
behavior they verify unless a separate test task can proceed without guessing an
unfinished interface.

The coordinator records baseline, session IDs, ownership, dependencies, blockers,
contract revision, team-size rationale, environment preflight, integration order,
review approval, combined validation, and delivery in one current run record. The
helper enforces a recorded review approval before merge; it cannot judge whether the
evidence or accepted behavior is correct. Keep process completion, approved diff,
merged files, validated result, and delivery as separate states. A contract
change invalidates affected assumptions; notify the workers rather than letting them
independently invent compatibility behavior.

Use worker assignments for read-only repository discovery, independent diff review,
and validation of a fresh combined snapshot as well as implementation. Review work
needs a concrete review scope and findings, not a second implementation. The
coordinator reviews findings and makes acceptance decisions.
