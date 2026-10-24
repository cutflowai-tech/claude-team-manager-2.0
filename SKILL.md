---
name: claude-team-manager-2
description: "Coordinate local Claude Code and Codex coding workers with isolated workspaces, reviewed skill use, approval before merge, and combined validation. Use for a coding team or parallel agent sessions; not for ordinary single-file edits or web chats."
---

# Claude Team Manager 2.0

Act as the coordinator from Codex or Claude; isolated Claude Code or Codex CLI sessions execute assigned work. The user's priority is reducing personally paid Astra usage: company-provided Claude has no marginal cost to the user. The user authorizes choosing Codex as a worker when its expected quality, tool access, or independent review value is better for a task. Preserve correctness, existing edits, account settings, and authorized scope. Retain configured models; measure actual model identity rather than labeling every Codex token as Astra.

## Division of work and usage measurement

- **Coordinator:** define outcomes, resolve material decisions, assign ownership, review evidence and risk, control integration, and accept the result. Keep briefs and returned context compact.
- **Workers:** use Claude for suitable execution at no marginal personal cost. Choose Codex for a specific assignment when its capabilities are likely to improve the result enough to justify its usage; record the reason and provider in the contract. Either provider may handle discovery, implementation, debugging, tests, documentation, focused review, and validation. Assign each shared file to one named writer. Use an independent read-only reviewer for substantial changes and a validation assignment for the combined snapshot.
- **Direct coordinator execution:** orchestration, measurement, targeted inspection, mechanical integration, skill discovery, and already-authorized external actions. Author implementation directly only for a concrete blocker or explicit user request; a short wait is not a reason to duplicate a worker's work. Do not run redundant Codex workers simply because a slot is available.
- **Measure each run:** when the coordinator runs in Codex, start [Astra usage measurement](references/astra-usage.md) before substantive preparation and close it with acceptance evidence. A Claude coordinator has no Astra coordinator usage to measure. Record Codex worker usage separately from either coordinator. If telemetry is unavailable, record that limitation and keep working; never replace missing measurements with an invented saving percentage.

## Skills and provider choice

Before assignment, identify relevant existing skills for the selected provider. Codex and Claude each discover their own installed and project skills; neither worker inherits the coordinator's loaded skill context. Put reviewed skill names and required paths in the task contract and pass names with `team.py add --skill`. Check availability in the actual worker environment. A skill written for one tool is reusable in the other only when its instructions, dependencies, and permissions fit there.

The coordinator may [search and stage skill repositories](references/skills.md) when a needed skill is missing. Inspect a candidate's `SKILL.md`, supporting scripts, tool dependencies, origin, and pinned commit before installing or assigning it. Cloning is not installation or permission to execute the skill. Workers do not search, clone, or install skills themselves.

## Worker effort

Use explicit **medium** effort for most Claude assignments, including discovery, routine implementation, tests, documentation, and focused review. The bundled helper passes `--effort medium` on both launch and resume; this is a session-scoped preference and preserves the selected model and global account settings.

Raise an assignment to **high** only for a concrete need, such as unresolved concurrency/lifecycle reasoning, a difficult root-cause investigation, or a consequential security/design review. Record the reason in its task contract and pass `--effort high` for that attempt. Return subsequent routine attempts to medium. Higher levels require an explicit user request or a recorded exceptional need; task length or the title "reviewer" alone is not a reason to escalate.

Check that the installed CLI supports the effort flag before dispatch. Record requested effort separately from any observed runtime behavior: adaptive per-turn effort and thinking-token counts do not prove an exact effective level. Apply this policy to future launches/resumes; leave running sessions undisturbed.

Codex workers keep the user's configured model and effort. Do not set a model or broader permission mode merely to route a task to Codex. Its CLI worker starts with a workspace-write sandbox; if a necessary operation is blocked, report the exact barrier for coordinator action rather than bypassing it.

## 1. Establish the job

Read project instructions and current changes before partitioning. Identify inherited parent instructions, effective provider project/local settings, and hooks: moving a workspace changes configuration ancestry. Convey relevant parent instructions in the task contract; explicitly include reviewed non-secret ignored configuration when needed. Confirm relative hook paths still resolve in the isolated layout. If required protections cannot carry over, resolve that before dispatch rather than silently omitting them. Identify the desired behavior, acceptance checks, dependency chain, and fragile shared interfaces. Check the installed CLI interface and authentication for each selected provider. Do not print credentials. If authentication is missing, continue preparation and offline checks; ask the user to complete CLI login themselves before a live run.

Choose the smallest useful team from the dependency graph, shared-file ownership, and available test/integration capacity. Three workers are appropriate only when three deliverables have ready inputs and independent writes/resources; use one builder plus review or staged waves when that fits better. Increase up to six only with a concrete independent assignment for each added worker. Record the rationale; more workers do not guarantee faster completion.

Use one worker when parallel assignments would spend more time on setup, review, or integration than they save. Add a worker only for a ready, independently testable deliverable with separate write ownership and runtime resources. In the current run record, state the expected parallel benefit and the integration cost; revisit the choice if coordination or rework grows. Do not fan out merely to reach a team-size target.

Default to a dated shared brief plus one short contract per worker, linking existing authoritative specifications. A full project handoff is not a universal dispatch prerequisite. Expand it for durable cross-tool transfer, interrupted ownership, migrations, security/lifecycle changes, or unresolved cross-repository risks. Resolve blocking unknowns with bounded discovery before dependent implementation; start ready independent work without waiting for unrelated documentation. Keep one current milestone/status entry point, reconciling superseded blockers there and marking historical snapshots as historical.

Remain accountable for shared API/schema decisions, dependency manifests and lockfiles, global configuration, integration, and any authorized deployment. Delegate detailed discovery and edits to named worker owners; inspect relevant dependency/security decisions before freezing a contract and surface conflicts rather than letting passing tests settle policy. Assign one writer to every shared file, including files where workers need different sections. Choose worker boundaries by independent deliverables rather than arbitrary file counts. Dependencies may justify staged waves rather than starting everyone immediately.

When file ownership or a shared interface is uncertain, run a short read-only discovery or contract wave first. Decide the interface and the single writer of shared files, then dispatch dependent work from that baseline. If discovery reveals a necessary out-of-scope edit later, revise the contract, notify affected workers, and recheck their readiness rather than accepting incompatible parallel changes.

**Ready to dispatch:** each assignment identifies its baseline/source version, contract revision, exact owned paths, concrete outcome, ready inputs/test resources, and observable acceptance. Repository freshness does not establish the deployed version; record uncertainty when live compatibility matters. Use [the task contract](references/task-contract.md).

Record a short [environment and decision preflight](references/operations.md#prepare) with effective parent/project instructions, hooks, required non-secret ignored inputs, dependency versions, runtime allocations, test discovery, and the reason for the team size. Resolve missing required inputs before launching affected workers. This is evidence of checked conditions, not a claim that an isolated workspace matches production.

## 2. Isolate and dispatch

Use the bundled helper described in [operations](references/operations.md). Create a baseline snapshot of current project content including eligible dirty/untracked files without changing the original index, branch, or working tree. Git workers operate in separate worktrees of an isolated repository. Non-Git projects use isolated copies. Inspect exclusions before dispatch; supply required non-secret ignored inputs deliberately. Keep credentials, production data, dependencies, and generated caches out of snapshots.

The worktree is file-collision isolation, **not an OS security sandbox or runtime-resource isolation**. For service-backed tests, allocate ports, database/volume namespaces and fixture reset ownership, and confirm imports exercise the worker checkout; see [runtime preflight](references/operations.md#runtime-preflight). Workers retain their normal account permissions. Keep assignments and tool access scoped; never use permission bypass, `--bare`, disable project hooks, or copy secrets to make a worker run. Preserve project instructions and the user's existing model settings. If an unattended session hits a permission barrier, surface the concrete missing permission or have the coordinator perform the already-authorized operation; do not repeatedly relaunch with broader access.

Launch a separate persistent session for each worker, with its provider, session ID, private log, and recorded assignment. Claude session IDs are reserved at dispatch; Codex IDs appear after its `thread.started` event. Use prompt files/stdin rather than shell-interpolated prompt text. Do not create workers recursively. Production services, external messages, pushing changes, and deployment remain coordinator responsibilities within the user's authorization.

**Dispatch complete:** every worker has a recorded session, workspace, ownership, start time, and status; no conflicting ownership has been assigned.

## 3. Coordinate while work progresses

Manage the critical path while workers run; give ready execution work to the selected provider. Prefer completion signals or bounded tool waits. When polling is necessary, request only compact status and read a targeted log excerpt on a change, blocker, or failure. Avoid spending coordinator turns on unchanged worker state or reading entire transcripts. Batch independent observations and keep the user informed without replaying worker logs. Never expose raw logs containing user data or tool credentials.

When a worker stops, distinguish completion from a crash, authentication error, permission denial, usage/quota limit, interrupted stream, or unfinished report. A process exit alone is not success. At meaningful partial milestones, keep a short checkpoint: changed files, missing integration, actual checks, and next action. Record quota blockage separately from permission failure in coordinator notes; preserve artifacts and avoid repeated calls that cannot clear the limit.

Choose explicitly between resuming the same session on a compatible baseline, handing preserved work to a replacement, and starting a newly baselined wave. A replacement is not a successful same-session resume. Verify the previous worker is stopped and audit its files before continuation. Record contract revisions and send the relevant difference to affected workers; recheck readiness after a change. Helper process status is separate from coordinator acceptance, integration, and delivery state.

If status is `orphaned`, the supervisor has exited while a process group remains. Inspect the recorded group and use the helper's explicit orphan-stop confirmation only when it still belongs to this run. Do not resume against a group that may still write. Once a worker has merged, start a fresh baseline for dependent work; the helper refuses a resume on the old baseline.

If work becomes coupled, pause the affected workers and reassign ownership explicitly. Do not let two workers implement the same change. Resolve a slow dependency by focusing or reassigning its worker before taking over implementation. Compare observed coordination, repeated work, integration effort, and provider usage before adding workers; report observations without inventing a serial-time baseline or claimed speedup.

**Worker complete:** required files are delivered within ownership, acceptance checks ran with actual results, unresolved issues are disclosed, and the coordinator has accepted the diff audit and required direct inspections.

## 4. Integrate and validate

Obtain an audit of each worker's entire diff against its baseline, including new and deleted files. Use the helper's ownership audit and, for substantial diffs, an independent read-only worker review. The coordinator reads the changed-file inventory, audit findings and evidence, then inspects shared contracts, security/lifecycle changes, suspected defects and conflicts directly; inspect the complete diff when its size or risk warrants it. Every change must be covered by review; a worker's self-report alone is insufficient. Treat out-of-scope modifications, unexpected symlinks, and generated artifacts as review failures. Ask the worker to remove them or explicitly revise ownership after reviewing their necessity. Do not silently expand ownership to pass a check.

Keep process completion, review approval, integration, and combined validation as distinct recorded gates. After inspecting the worker result, full diff, ownership audit, and required checks, write a concise review decision file and run `team.py approve --evidence ...`. Approval records the diff fingerprint and evidence hash. `merge` refuses unapproved or subsequently changed worker files. A reviewer report alone does not grant approval; the coordinator makes the decision.

Before applying an owned file, compare the current destination to the captured baseline. Preserve any post-snapshot user changes; resolve those conflicts deliberately. Review file deletions and keep integration sequential. Use the helper's conflict checks rather than bulk directory replacement. After a worker has been integrated, use a fresh baseline for follow-up work that depends on the merged result.

The helper stages approved bytes before copying and writes a per-attempt merge journal. If a merge stops partway through, inspect the journal's `applied` and `pending` paths against the destination before retrying. The journal supports recovery; a multi-file merge is not an atomic transaction.

Have a worker run focused checks during integration, then the required checks on the exact combined result; use a fresh isolated validation assignment when needed. The coordinator verifies commands, snapshot identity, evidence and unresolved risks, performing a targeted independent spot-check where it improves confidence rather than repeating all worker work. For cross-app UI/auth or lifecycle changes, prove one early end-to-end path before broad coverage. Verify new tests are included by the chosen discovery command. Bind results to the tested snapshot and freeze test inputs during execution; use [verification and delivery](references/operations.md#verification-and-delivery) when preparing acceptance evidence. Repeat broad checks for changed inputs, failures or unresolved risks, not after every trivial step. Worker checks do not prove combined correctness.

For work that joins at a shared interface, integrate the first thin vertical path as soon as its dependencies are ready and run a small combined smoke test. Give failures back to their owners before the remaining work accumulates. Run the full required regression suite once the combined snapshot is stable, and again only if relevant inputs change.

Track implementation, integrated/fixture proof, packaged artifact and authorized user delivery separately, marking irrelevant stages not applicable. Deployment or update tasks require evidence from the intended delivery channel and exact artifact/configuration authority; a successful local test feed is not production delivery. Stay within the authorized milestone and report remaining external prerequisites.

**Job complete:** integrated behavior meets acceptance criteria, required checks and all applicable packaging/delivery gates within the authorized milestone passed, no managed worker is still writing, and the final response states what changed, evidence, any real limitation, applicable coordinator Astra usage, and recorded Codex worker usage separately. Report saving percentages only against a measured comparable baseline; otherwise say they are not yet measurable. Keep any usage ledger, useful session IDs and reports available for follow-up. Remove temporary workspaces only after successful integration and only when their contents are recoverable; do not erase resumable sessions or user work automatically.

For future team-size decisions, record observed elapsed time, worker count, rework causes, rejected integrations, and defects found by combined validation alongside Astra tokens per accepted result. Do not convert these observations into a speedup or money-saving claim without a comparable measured baseline.
