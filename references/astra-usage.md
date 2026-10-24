# Astra usage and comparable savings

The user pays personally for Astra and has company-provided Claude at no marginal
personal cost. When the coordinator runs in Codex, optimize paid coordinator usage
per accepted outcome; Claude monetary usage is outside this measurement. A Claude
coordinator has no Astra coordinator usage and does not start this ledger. Keep
machine capacity, correctness and authorization constraints. Do not run an
expensive Astra-only duplicate just to create a benchmark.

## Start and close a run

Use `scripts/astra_usage.py` with Python 3 standard library. Keep its ledger in the
private run directory, outside the source repository, and invoke its commands serially.
The helper reads the coordinator's local Codex rollout, never Claude logs or credentials.
It writes only token/model/settings metadata, boundaries, scope, and evidence references.

Set `USAGE_TOOL` to this skill's resolved absolute `scripts/astra_usage.py` path and
`TEAM_RUN` to the run directory used for coordination:

```sh
python3 "$USAGE_TOOL" start --run "$TEAM_RUN" \
  --scope "The concrete accepted deliverable" \
  --comparison-key "scope-and-acceptance-contract-revision" --strategy delegated
python3 "$USAGE_TOOL" checkpoint --run "$TEAM_RUN" --phase planning
# Later: dispatch, review, rework, integration, or delivery, only when meaningful.
python3 "$USAGE_TOOL" finish --run "$TEAM_RUN" --accepted \
  --evidence /absolute/path/to/accepted-delivery-evidence.md
python3 "$USAGE_TOOL" report --run "$TEAM_RUN"
```

Start before substantive discovery/planning, not only before launching workers. The
boundary includes the **entire coordinator turn containing start**, including initial
planning/tool output already recorded. If unrelated work occurred earlier in that
turn, disclose the extra scope instead of silently attributing it to delegation.
Checkpoints are cumulative snapshots, not separate bills to add together; differences
between checkpoints can describe observed phase overhead. Include corrections and
coordinator implementation exceptions in the run record.

`finish` seals the end turn. It can be called without `--accepted` for an unsuccessful
or interrupted run; record the blocker separately. Only supply `--accepted` when the
deliverable actually passed its agreed gates. `report` refreshes the sealed interval
without counting a subsequent unrelated turn. A final in-turn snapshot is provisional
because the current model response/final answer may not yet have been recorded. Refresh
after the finish turn completes (via a terminal, or the next coordinator turn) before
claiming finalized totals. This refresh is a local read; it does not call a model.

Automatic source discovery uses `CODEX_THREAD_ID` and `CODEX_HOME` (or `~/.codex`).
Explicit `--source /absolute/rollout.jsonl` and optionally `--thread-id` support a known
source location. The parser supports native `token_usage_record` events plus turn
model metadata observed in this installation on **2026-10-22**. Rollout formats are
implementation details: unsupported/missing telemetry is **unavailable**, not zero.
If discovery fails, keep working and use a fresh measurement directory with the
correct source when available; record which preparation interval was missed. Keep
the original unavailable ledger as evidence of that gap.

Use one ledger per coordinator thread and scope. If coordination moves to another
thread, start a new segment and disclose that multiple segments must be reconciled;
the helper does not silently aggregate other chats, account usage or Codex workers.
Codex workers are an allowed provider when their expected task fit warrants them.
`team.py status` reports recorded Codex worker token counts separately by session;
they do not enter this coordinator ledger. Include both categories in the final
run record without adding cached or reasoning subsets twice. A missing or
interrupted Codex event stream means worker usage coverage may be incomplete.

## Read the results correctly

The run contains `usage/astra-usage.json` and `usage/astra-usage.md`:

- Actual model breakdown, response count, settings when recorded, and start/end coverage.
- Astra input, cached-input, uncached-input, output and total tokens. Reasoning tokens
  are a **subset of output**; cached tokens are a **subset of input**. Do not add these
  subsets again. An unavailable optional counter stays null.
- Other coordinator models remain separate. A run on Sol is not Astra usage; a mixed
  run reports its model split and must be disclosed in any interpretation.
- Native responses are deduplicated by response ID. Mirrored `token_count` events are
  not added. Native cumulative counters check for gaps/resets when available; warnings
  prevent automatic savings comparisons. Counts reflect recorded model attribution;
  unreported server-side rerouting cannot be reconstructed.

Tokens measure activity. They do not directly measure money spent or subscription
allowance consumed. Cache mix, output mix, model and speed tier affect charging.
Keep any monetary/credit estimate separate, label it an estimate, and use verified
rates for the user's billing mode and speed at the observation date. Unknown rates
remain unknown; do not embed a permanent rate card in this skill. Account-wide quota
snapshots may be optional context, but other chats and resets make their delta unsuitable
as the task's Astra savings measurement.

## Compare accepted outcomes

Use a naturally available, actually measured **Astra-only** accepted run as baseline.
Do not invent its usage from task count, code size, Claude tokens, wall time, or a
guess about what Astra would have spent. Record it with `--strategy astra-only` when
that work is independently requested; the default remains delegated execution.

Both runs need matching scope/acceptance keys, accepted evidence, complete coverage,
and comparable difficulty, model, reasoning and speed settings. Inspect differences
in starting context and cache conditions too. The key is a comparison aid, not proof
that two arbitrary tasks are equivalent. Then run:

```sh
python3 "$USAGE_TOOL" compare --baseline /absolute/baseline-run \
  --candidate "$TEAM_RUN" --confirm-comparable
```

The tool refreshes provisional sealed ledgers (retaining finalized measurements)
and reports reduction percentages by token
category: `100 * (baseline - delegated) / baseline`. A negative value is an increase;
a zero denominator is undefined, not 100% saving. Its total-token percentage is
**recorded Astra token reduction**, not a money/quota saving or proof of causality.
For a monetary saving, compare verified billed costs or like-for-like weighted estimates
instead. Never rebrand a token reduction as an exact financial saving.

Until a valid baseline exists, report consumption and **saving not yet measurable**.
The final user update should name the ledger, accepted milestone, observed Astra
counts/other models, incomplete coverage if any, and comparison availability. Keep it
short; the full ledger stays on disk. Telemetry failure should not block useful work.

For choosing future team sizes, keep a separate lightweight operational record:
accepted outcome, worker count, observed elapsed time, rework causes, rejected
integrations, and defects found by combined validation. Compare Astra tokens per
accepted outcome when scopes are similar, but do not turn that trend into a claimed
saving percentage. These measurements complement the token ledger; they do not
change its accounting or establish causality by themselves.

Sources checked 2026-10-22: [OpenAI app-server usage documentation](https://learn.chatgpt.com/docs/app-server)
distinguishes thread activity from account-wide usage; [pricing documentation](https://learn.chatgpt.com/docs/pricing)
distinguishes token categories, credit pricing and included subscription limits.
