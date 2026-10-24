# Local team operations

The helper targets macOS/Linux and uses Python 3.9+ standard library and Git (including for its isolated baseline),
and an installed `claude` or `codex` executable for each selected worker. Discover flags with `team.py --help` and
subcommand `--help`; inspect the provider CLI help when it changes. The helper is a
local process/workspace coordinator, not a security sandbox or a replacement for
code review.

Set these variables to explicit absolute paths; do not reuse HOME or CODEX_HOME.
Use the scripts directory of the installation that loaded this skill:

```sh
TEAM_TOOL_DIR="/absolute/path/to/claude-team-manager-2/scripts"
TEAM_TOOL="$TEAM_TOOL_DIR/team.py"
TEAM_RUN="/absolute/private/run-directory"
TEAM_PROJECT="/absolute/project"
```

For a default personal installation, that scripts directory is
`${CODEX_HOME:-$HOME/.codex}/skills/claude-team-manager-2/scripts` in Codex or
`$HOME/.claude/skills/claude-team-manager-2/scripts` in Claude Code.

## Prepare

```sh
claude auth status  # when assigning Claude workers
codex login status  # when assigning Codex workers
python3 "$TEAM_TOOL" init --project "$TEAM_PROJECT" --run "$TEAM_RUN"
python3 "$TEAM_TOOL" add --run "$TEAM_RUN" --worker feature-a \
  --provider claude \
  --own src/feature-a.ts --own tests/feature-a.test.ts \
  --task-file /absolute/feature-a-task.txt
```

Choose a run directory outside the source project, such as a uniquely named
subdirectory of a user-private temporary directory. `init` snapshots the working
content; it does not commit, stash, reset, or clean the original project. Review
its output/exclusions before sending context. Ignore handling is not a secret
scanner: inspect unusual filenames and project contents for private data before
snapshotting them. Symlinks and unsupported file types require explicit coordinator
handling rather than automatic copying or integration.

Before dispatch, save one short current run record outside the project. Record the
source snapshot and deployed-version uncertainty, relevant parent/project
instructions, effective provider settings and hook paths, reviewed ignored inputs,
dependency versions, test discovery command, and any runtime ports/namespaces or
fixture reset owner. Name each ready deliverable, shared-contract writer, dependency,
and why the expected independent work justifies the worker count and selected
provider. List any reviewed skills with their source commit and provider path;
see [skill discovery and staging](skills.md). Check required
items in the actual worker workspace; the record is not a substitute for a working
environment check. A read-only discovery wave is useful when ownership or the shared
interface cannot yet be specified accurately.

For required gitignored non-secret configuration, inspect it first and use repeated
`init --include .claude/settings.local.json` arguments before the snapshot is made.
The helper still refuses known secret paths. Parent `CLAUDE.md` instructions and
settings outside the project are not automatically transplanted: convey applicable
instructions in the assignment and verify needed hooks/configuration resolve in the
new workspace. Do not copy broad permissions or secrets blindly. If a required hook
cannot run correctly in isolation, resolve that prerequisite before launching.

Use exact project-relative file paths with `--own` for both existing and intended
new files. Omit ownership for a read-only assignment. Ownership is a merge gate,
not an OS-enforced write restriction. Shared contracts/configuration remain coordinator
decisions; assign their edits to one named worker with exact ownership.

Use `--provider codex` when Codex is a better fit for a specific assignment, and
record the expected benefit in its contract. The helper runs Codex with its
configured model and effort in a `workspace-write` sandbox; it never enables
bypass flags. Codex sessions report their actual session ID after the first
`thread.started` event. `--effort` and `--allowed-tools` apply only to Claude.
Pass `--skill name` for each relevant, reviewed skill that is available to that
provider. The helper names those skills in the worker prompt; it does not install
or copy them. Workers may read supporting files outside their owned paths but
must not modify those paths.

Workers have independent dependency caches. Inspect the project's package manager
and lockfile, then prepare only the dependencies needed for their checks. Avoid
symlinking writable caches/node_modules from the original project; lifecycle scripts
and generated outputs can mutate them. Avoid concurrent dependency installation
when it would overwhelm the machine. If dependencies cannot be prepared, record
the limitation and run the relevant checks during coordinator integration.

## Runtime preflight

For assignments that execute services or integration tests, confirm required tools
resolve on this machine and run one small relevant environment check before fan-out.
Check actual paths (including spaces), allowed fixture inputs and dependency versions.
Verify imports, mounts and test configuration use this worker's snapshot rather than
an original checkout or stale mock. Missing source/live versions are explicit unknowns.

Record resources only where needed: worker → ports, compose project/database namespace,
volumes/storage root, fixture lifecycle/reset owner and heavy-test concurrency. Assign
one owner to shared services or serialize their use. Worktrees do not isolate these
resources. Reset only disposable fixtures belonging to this run; never delete user or
production data to repair a stale fixture. Keep reproducible environment failures
separate from product failures, with targeted transport/health evidence before retry.

## Run and observe

```sh
python3 "$TEAM_TOOL" launch --run "$TEAM_RUN" --worker feature-a
python3 "$TEAM_TOOL" status --run "$TEAM_RUN"
```

Dispatch independent workers without waiting for earlier ones to finish. The
supervisor preserves exit status and streams Claude events to private worker logs.
Inspect the final Claude result as well as process status. Tool permission denials,
partial results, and reports of unfinished work are not a completed deliverable.

Claude launch and resume pass session-scoped `--effort medium` by default. Use
`--effort high` only under the [effort policy](../SKILL.md#claude-effort), recording
the reason in the task contract. Each attempt records its requested effort in the
worker state and exact command; resume defaults back to medium unless overridden.
The selected model, permission mode, and global account configuration are preserved.
For Codex, launch uses `codex exec --json` and resume uses `codex exec resume`.
The supervisor stores a Codex session ID, the final agent message and recorded
`turn.completed` token counts. Those counts are separate from the coordinator's
Astra ledger; an interrupted stream may have incomplete usage. A Codex CLI task
that needs approval or external access may stop and require coordinator action.
The optional `--allowed-tools` value is explicit tool preapproval: use it only for
operations already authorized for this assignment and scope paths narrowly. Never
substitute bypassPermissions or dangerously-skip-permissions. A fixture test may
preapprove its exact disposable owned file with an `Edit` path rule, which governs
both Edit and Write. Absolute rules use two leading slashes; use the canonical
resolved workspace path. Example: `--allowed-tools 'Edit(//private/tmp/team/workspaces/a/a.py)'`.
A `Write(path)` rule does not grant path-scoped writing on the verified CLI. These
rules follow [Claude's permission documentation](https://code.claude.com/docs/en/permissions#read-and-edit).
Do not add a bare `Write` or `Edit` rule to work around an incorrect path pattern. Production commands need
separate scope review; the skill's invocation alone does not authorize them.

```sh
python3 "$TEAM_TOOL" resume --run "$TEAM_RUN" --worker feature-a \
  --task-file /absolute/feature-a-correction.txt
python3 "$TEAM_TOOL" stop --run "$TEAM_RUN" --worker feature-a
```

Resume a stopped/completed worker only when its baseline remains appropriate. The
helper retains its session ID. After integration, create a new run snapshot for a
new dependent wave. The supervisor drains its remaining process-group children before recording completion. Worker-created background servers must not outlive a turn. Stop affects only the recorded managed process group; do not kill
unrelated Claude processes. Before retrying a failure, identify the cause and a
changed condition that makes retry useful. Pause the affected workers on persistent account/permission
failures and preserve their runs for recovery; continue independent authorized work.

If `status` reports `orphaned`, its supervisor is gone but the recorded process group
still has members. Inspect the group's member PIDs and commands with `ps` and confirm
they belong to this run before using `stop --confirm-orphan-pgid <recorded-pgid>`.
The explicit confirmation avoids automatically terminating a different process if
a process group ID has been reused. Do not resume while the group remains alive.

## Review and integrate

```sh
python3 "$TEAM_TOOL" audit --run "$TEAM_RUN" --worker feature-a
python3 "$TEAM_TOOL" approve --run "$TEAM_RUN" --worker feature-a \
  --evidence /absolute/private/review-feature-a.md
python3 "$TEAM_TOOL" merge --run "$TEAM_RUN" --worker feature-a
```

Review the worker's results, ownership audit, independent review findings and the
diff areas required by the skill's coordinator review policy before merge; keep
bulk discovery and full-log analysis with Claude. Audit examines modifications,
additions, deletions, and out-of-ownership changes. Source files changed since the
snapshot cause a conflict; do not force-overwrite them. Inspect both versions and
resolve deliberately, or start a fresh baseline. Keep merges sequential.

The evidence file for `approve` should record the diff fingerprint, review decision,
actual worker checks and remaining risks. `approve` records the current fingerprint
and evidence hash; a later worker edit requires another review and approval. It does
not infer quality from a successful process exit. `merge` stages the approved source
bytes, checks source conflicts, and writes a journal under `merge-journals/`. On an
interrupted or failed merge, inspect the journal's `applied` and `pending` paths and
the destination before retrying. A pending path may already have been copied if the
process died before updating the journal. The operation is recoverable, not atomic.

The helper does not run project tests, accept the worker's claim of success, commit,
push, or deploy. Assign combined-snapshot tests and fixes to Claude; the coordinator
accepts evidence and controls merges and authorized external actions. On failure, inspect destination
state before retrying integration; retain the baseline and worker workspace until
recovery is complete. If a merge stops partway through because of an OS error,
report partial state and recover changed paths deliberately instead of claiming
an atomic transaction.

When multiple deliverables meet at a shared interface, merge the first ready thin
path and run one small combined smoke test before completing the remaining wave.
Record the failure and return it to the appropriate owner. Once the combined inputs
are stable, run the full required regression suite on that exact snapshot.

## Verification and delivery

Before acceptance runs, identify the exact integrated snapshot/build and test command.
Use a commit plus tracked/untracked change fingerprints or a content manifest for an uncommitted tree;
a base commit alone does not identify worker edits. Freeze files mounted into running
tests, or test an immutable build. If inputs change mid-run, rerun affected checks and
keep the earlier result diagnostic rather than final acceptance evidence.

Confirm test discovery includes newly added modules; report collected/run/skipped
counts when available, without treating a larger test count as proof of correctness.
Check one real integration path early where UI embedding, authentication, packaging or
lifecycle boundaries are uncertain. Preserve the full required final regressions.

For each gate, distinguish who observed it (worker claim versus coordinator-checked)
from where it ran (unit/mock, isolated fixture, packaged artifact, live system). Keep
unavailable hardware, credentials, signing and owner acceptance explicit. Do not label
an isolated test as release verification or expand authorization to close an unavailable gate.

For delivery work, name the version/configuration authority and intended release channel.
Verify the exact artifact through the authorized owner-equivalent install/update/deploy
path, including recovery behavior where required by that project. If scope ends at a
local build, report that milestone as complete with delivery still pending. Reconcile
current milestone/status text when scope changes; retain dated history as references.

## Reports and cleanup

Report actual elapsed durations and blockers; do not claim measured acceleration
without a comparable serial baseline. Keep one dated current status record with
baseline/contract revision and next action; other documents link to it. Record the final
checks and remaining work. For a retrospective, keep a lightweight sanitized ledger of
context level/team-count rationale, blockers, clarification/rework/rerun causes and
integration outcomes. Preparation/dispatch/wait/integration timing is optional and must
be directly observed; do not infer active work from session lifetime or require exhaustive
metrics before dispatch. Never invent missing historical measurements.
Alongside token usage, note worker count, elapsed time, rejected integrations,
rework causes, and defects discovered in combined validation. Use these observations
to choose future team sizes; they are not a savings percentage by themselves.
Keep the separate [Astra usage ledger](astra-usage.md), including its final recorded
boundary and acceptance evidence; do not delete it with disposable worktrees.
Report Astra token consumption independently of account-wide quota percentages or
wall time. Claude cost is outside this user's optimization objective. Comparable
measured baselines are required for savings claims.
Keep session IDs and minimal reports for resumption. Raw event logs may contain
source or private values; do not paste them into chat. Remove run directories only
when no process is active, merged work is verified, and remaining artifacts are
recoverable or explicitly disposable.
