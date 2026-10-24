# Claude Team Manager 2.0

A reusable agent skill for coordinating local Claude Code sessions as a coding team. A coordinator partitions independent tasks, isolates worker changes, tracks sessions, integrates reviewed results, and verifies the combined behavior.

## What it does

- Chooses the smallest useful team from ready independent work, with up to six concurrent workers.
- Uses a shared brief and focused assignments; expands handoffs only when the task needs durable detail.
- Snapshots eligible dirty and untracked project files without changing the original Git index or branch.
- Gives Git workers isolated worktrees; non-Git projects use separate copies.
- Enforces exact file ownership, requires recorded review approval for the audited diff, and refuses to overwrite source changes made after the snapshot.
- Stages approved files and records a per-attempt merge journal for recovery from partial integration.
- Tracks persistent Claude sessions, logs, failures, resumption, and managed process cleanup.
- Flags orphaned process groups for inspected, explicit cleanup.
- Separates worker completion, integration evidence, packaging, and actual user delivery.
- Encourages a discovery wave for uncertain shared interfaces and an early combined smoke test.
- Records coordinator token usage by model and compares Astra usage only against a measured, comparable accepted baseline.

The skill does not guarantee a speedup. Worktrees prevent edit collisions; they are not an OS sandbox and do not isolate ports, databases, or external services. Model and permission settings are preserved by default. The coordinator remains responsible for review, acceptance checks, and authorized deployment.

## Requirements

- macOS or Linux
- Python 3.9 or later
- Git, including for isolated baseline snapshots of non-Git projects
- Claude Code installed and authenticated for live worker sessions

The helper and its offline tests use only the Python standard library.

## Install

Clone into your agent skills directory on a machine where the destination does not already exist:

```sh
git clone https://github.com/cutflowai-tech/claude-team-manager-2.0.git \
  "${CODEX_HOME:-$HOME/.codex}/skills/claude-team-manager-2"
```

This repository is private; cloning requires repository access. If a copy is already installed, review and preserve local changes before updating it.

## Use the skill

Ask your coordinator:

> Use $claude-team-manager-2 to implement [task] in [project directory], coordinate the Claude Code workers, review and integrate their changes, and verify the result.

Start with [SKILL.md](SKILL.md). The [assignment template](references/task-contract.md) defines worker deliverables, ownership, baseline, contracts, and evidence. The [operations guide](references/operations.md) covers setup, permissions, runtime resources, and integration.

## Helper commands

```sh
python3 scripts/team.py --help
python3 scripts/team.py init --help
```

Commands: `init`, `add`, `launch`, `resume`, `status`, `audit`, `approve`, `merge`, and `stop`. `_run` is an internal supervisor command. Keep run directories outside the source project and follow the operations guide before dispatching workers.

`approve` records the reviewed diff fingerprint and evidence. `merge` requires that approval, checks ownership and baseline conflicts, stages approved bytes, and keeps a recovery journal. It does not run project tests, commit, push, or deploy. Validate the integrated result. Ignored inputs are omitted by default; reviewed non-secret files can be supplied explicitly with `init --include`.

## Verification

```sh
python3 scripts/test_team.py
```

The offline suite uses disposable fixtures and a fake Claude executable. It covers dirty Git snapshots, non-Git projects, concurrent workers, review approval, ownership violations, source conflicts, staged merge and journal recovery, symlink protection, failures, session resumption, and process cleanup. It requires no Claude account and makes no live Claude calls.

A smoke test of the original Claude Team Manager ran three real Claude Code sessions concurrently. The 2.0 changes have been checked with offline fake-Claude tests; they have not yet had a separate live Claude run. The original smoke test is not evidence that the new approval or recovery flow works with a live account.

The instructions also incorporate reviewed project retrospectives. Those reports informed coordination practices; they do not prove that this helper was used in those historical projects or that parallelism reduced their completion time.

For Astra usage accounting, see [references/astra-usage.md](references/astra-usage.md). The ledger records coordinator usage metadata and does not estimate money or subscription quota without verified billing data.
