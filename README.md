# ResponsiveGPT

Research codebase for risk-constrained, feedback-efficient adaptation of ego
driving preferences. The current route uses public traffic data and controlled
simulation feedback, with following margin, smoothness, and progress as the
initial longitudinal preference dimensions.

The intended contribution is to separate environmental constraints, temporary
intent, and persistent preferences, then use fast decisions and slow evidence
integration to support adaptation. This contribution is under development:
existing profile updates and historical replay results do not establish it.

## Using the source checkpoint

To run the applicable G6 DEV-05 batch, use **one command** from the checkout:

```sh
./scripts/run_g6.sh
```

With the verified stopped `g6_dev05_fb4efeb1_01` present, this selects only the
nine positions never claimed, enrolled or charged. The failed first slot is
not restarted. The command issues a separate signed release, then runs positions
2 through 10 serially in `runs/g6_dev05_fb4efeb1_01_untouched_nine_v1`.
Limits: 5,400 attempts, 18 million tokens, 4.5 hours, USD 166.97 local metering
cap (not a billing guarantee). A later invocation reports the existing supplement;
it does not repeat it. Interrupted or inconsistent evidence is never treated as
an empty slot. The original batch stays stopped; follow-up observations are
from the same units, not new independent samples.

To start **only target 01 / fixed_profile** from frame 0 as a separate
post-hoc development diagnostic after the nine-slot batch has completed:

```sh
./scripts/run_g6.sh --first-slot
```

The output is `runs/g6_dev05_fb4efeb1_01_posthoc_first_fixed_v1/`. This is one
new 900-frame run (600 adaptation, 300 frozen), not a continuation of the old
865 frames. The old unknown request and all nine completed slots remain untouched.
Limits: 600 attempts including local embeddings, 2 million tokens, 30 minutes,
USD 18.56 in local metering. Repeating the command cannot dispatch a second run.
This observation does not replace the missing prespecified pair.

For a fresh ten-slot roster with no overlap, the original limits still apply:
5 hours and USD 185.53. Both paths check the host and sign locally; neither
requires a confirmation phrase or copying a digest.

Encrypted owner keys still need authentication. For unattended runs on macOS,
the launcher can use existing generic password items with service
`ResponsiveGPT.DEV05.<role>` and account equal to the SHA-256 of that role's
registered raw public key (`authority`, `enrollment`, `evaluator`). It does not
create items or change their access controls. If an item is absent, it can
unlock the corresponding key at a local terminal; without a terminal it stops.

The checkpoint includes the Python implementation, tests, example configuration,
method specifications and the R4 writer modules. A fresh checkout can inspect
the development CLI and run focused offline tests with the project environment
(CPython 3.12 for connection-stage diagnostics).

```bash
python -B scripts/run_g6_cloud_development.py --help
PYTHONPATH=src python -B -m unittest discover -s tests -p 'test_g6_transport_observer.py'
```

For G6 development preference comparisons, use the read-only v2 report:
`python -B scripts/report_g6_frozen_preference.py slot <run-directory>` for one
trajectory, or `python -B scripts/report_g6_frozen_preference.py write-context`
for the sealed eight-slot comparison. Use `preference_loss` and its identification
interval for comparisons. `raw_behavior_loss` is descriptive, including when
safety constraints make preference attribution impossible.

The acceptance registry, verification scripts and evidence indexes are versioned.
Full G6 validation also reads the sealed holdout and exposure inputs, raw evidence
and the R4 writer's original binding. Follow the
[evidence archive and recovery guide](docs/archives/20261128-pre-refactor-v1/README.md)
to restore these files at their original paths and verify their SHA-256 digests
before running the acceptance commands below. Historical batch authorizations
have been consumed.

## Current Status

As of 2026-11-28, the local acceptance registry records G0–G5 as PASS and G6 as IN_PROGRESS.
The full ResponsiveGPT service now feeds a common execution checker and a real
longitudinal environment, followed by independent controlled feedback.
All 17 findings and all six architecture controls are VERIFIED.
C1–C5 remain NOT_EVALUATED. G7 and G8 have not started.

The [W6 evidence](docs/verification/20261107_remediation/W6_v1/README.md)
contains 527 passing offline regressions, 14 actual process-death scenarios,
four maximum-frame executed runs and four complete CLI replay revalidations.
The [execution contract](docs/plans/20261028_execution/simulator-contract.md)
records source-time IO barriers, immutable logs, independent scoring and recovery.
The [W7 closure audit](docs/verification/20261108_remediation/W7_v1/README.md)
completes the original remediation audit. The [cloud pilot](docs/verification/20261108_cloud_pilot_v1/README.md)
records two real gpt-5.2 episodes. The most recent offline regression run in the evidence workspace passed 638 tests. The R4 v2 development batch stopped after one unresolved cloud request. Four slots remained unstarted, leaving zero observed R4 pairs.
The [three-backbone integration](docs/verification/20261108_multimodel_integration_v1/README.md)
added Claude Sonnet 5.5, Qwen3.8-27B and DeepSeek V4 Pro. The new [.env-driven flow recheck](docs/verification/20261108_env_flow_recheck_v1/README.md)
passes all three 30-frame technical checks; the earlier Claude unknown call remains preserved.
See the [configuration and exact commands](docs/configuration/cloud-backbones.md). No cross-model effect claim is established.

The [W0 contract bundle](docs/plans/20261028_execution/contracts/20261107_w0_v1/README.md)
defines the selected deterministic longitudinal task, schemas, update rule,
risk/control mapping, evaluation semantics, and exposure boundaries.

The only execution entry is
[the staged execution plan](docs/plans/20261028_execution/README.md).
Its [scope alignment](docs/plans/20261028_execution/scope-alignment-review.md)
defines the current work; older plans remain historical context.

| Material | Entry |
| --- | --- |
| Contribution gap and cleanup review | [2026-11-02 review](docs/audits/20261102_contribution_gap_v1/README.md) |
| Acceptance requirements | [49 criteria](docs/plans/20261028_execution/acceptance-criteria.csv) |
| Evidence and stage status | [Registry](docs/plans/20261028_execution/acceptance-registry.json) |
| Method and formal freeze | [Protocol](docs/plans/20261028_execution/protocol-freeze.json) |
| Proposed method background | [Closed-loop design](docs/plans/20261026_personalized_agent/OVERALL_CLOSED_LOOP_20261028.md) |
| Historical result eligibility | [Disposition](docs/plans/20261028_execution/legacy-results-disposition.csv) |
| Historical commands, NAS, plots, and data layout | [Reference index](docs/reference/20261102_legacy_workflows/README.md) |

## Local Acceptance Check

From the repository root:

```bash
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
```

G5 integration is accepted; G6 development comparisons and formal freeze remain pending.
Engineering acceptance does not establish scientific support.
The checker validates evidence structure; read the actual evidence as well.

## Implementation Boundaries

The reusable implementation includes the reactive service, risk planning,
profile templates and learner, RAG support, caches, budgets, replay adapters,
and experiment analysis. Typed preference state, feedback, slow inference and real local execution are integrated.
Real-model validation and new-route experiments still require their stage gates.

Controlled simulation feedback is not human-subject feedback. A trajectory
replay does not measure the consequences of the agent's actions. State or
memory updates are not model fine-tuning. Historical matrix completion is not
evidence for the new preference method.

## Repository Layout

- `src/responsivegpt/application/`: services, profile learner, planning, memory.
- `src/responsivegpt/domain/`: models, triggers, and decision logic.
- `src/responsivegpt/infrastructure/`: model transport, storage, caches, retrieval.
- `src/responsivegpt/rag/`: evidence construction and grounding checks.
- `src/responsivegpt/interface/`: replay runners, adapters, and legacy tools.
- `src/responsivegpt/evaluation/`: behavior, risk, and historical evaluation.
- `src/responsivegpt/experiments/`: existing matrices and analysis utilities.
- `docs/plans/20261028_execution/`: current execution rules and acceptance.
- `docs/audits/`: versioned audit evidence; sealed snapshots stay immutable.
- `docs/reference/`: historical workflow documentation.
- `src/responsivegpt/data/`: lightweight committed knowledge/profile templates.
- `data/`, `runs/`, `nas_runs`: ignored local data or result locations.

Outputs default to local storage. Historical NAS results and accepted audit
snapshots remain read-only. Local credentials remain outside Git. Model calls,
training, full matrices, and interrupted billable requests follow the actual
authorization and stage gates in the execution plan.

**G6 same-state planning probe (offline development only).** From the repository
root, use a new local output directory outside the source archive:

```sh
export ARCHIVE='/path/to/read-only/ResponsiveGPT-archive'
OUT=$(mktemp -d)
python3 scripts/run_g6_planning_probe.py prepare --archive "$ARCHIVE" --panel "$OUT/panel.json"
python3 scripts/run_g6_planning_probe.py fixture --archive "$ARCHIVE" --panel "$OUT/panel.json" --output "$OUT/null"
python3 scripts/run_g6_planning_probe.py fixture --archive "$ARCHIVE" --panel "$OUT/panel.json" --fixture hint-sensitive --output "$OUT/signal"
```

The panel stores request hashes, not prompt text. The two fixture runs exercise
pairing and the common safety controller. Neither produces real model responses
or scientific effect estimates. There is no paid execution flag in this fixture tool.

The separate [bounded batch runner](scripts/run_g6_planning_probe_batch.py)
uses the sealed panel, the project SDK and the durable request ledger. Use
`mock --archive "$ARCHIVE" --directory "$OUT/http"` for a network-free SDK test;
`inspect` with the same arguments reads the ledger without resending. The
single-use live draft is separate: `prepare` makes no calls, and `execute`
requires new explicit approval bound to the exact draft and caps. See the
[transport review](docs/verification/20261129_g6_planning_probe_transport_v1/README.md).

To examine the consequences of the already collected first actions without
calling a provider, run the one-physical-step branch experiment:

```sh
python3 scripts/run_g6_planning_rollout.py --archive "$ARCHIVE" --output "$OUT/rollout"
```

It uses the same continuation controller in each branch, scores the original
preference windows, and retains censored windows. See the
[paired rollout results](docs/verification/20261129_g6_planning_rollout_v1/README.md).

To isolate persistent profile changes on the six observed development freeze
episodes, run `python3 scripts/run_g6_profile_transfer.py --archive "$ARCHIVE" --output "$OUT/profiles"`.
This offline runner compares each user's initial and adapted profile with a
uniform speed-step diagnostic under the same zero-bias controller. See the
[profile substitution results](docs/verification/20261129_g6_profile_transfer_v1/README.md).

To check what feedback was actually available at the original update decisions for
the three unchanged development profiles, run
`python3 scripts/audit_g6_held_feedback.py --archive "$ARCHIVE" --output "$OUT/held-evidence"`.
The audit writes the time-bounded evidence before joining any retrospective outcomes:
[held feedback results](docs/verification/20261129_g6_hold_evidence_v1/README.md).

To check whether those users had budget-neutral opportunities to ask about speed
in their other adaptation context, run
`python3 scripts/audit_g6_speed_opportunities.py --archive "$ARCHIVE" --output "$OUT/speed-opportunities"`.
See [the opportunity audit](docs/verification/20261129_g6_speed_opportunity_v1/README.md)
for the distinction between a measurable physical response and an observed user preference.

For the offline follow-up with the same eight query times, run
`python3 scripts/run_g6_dimension_query.py --archive "$ARCHIVE" --output "$OUT/dimension-query"`.
The [paired feedback-protocol experiment](docs/verification/20261129_g6_dimension_query_v1/README.md)
reports what changed in the learned profiles and in the frozen driving outcomes, including regressions.

To audit prospective warning signals on those historical commits without rewriting a profile,
run `python3 scripts/audit_g6_gap_warning.py --output "$OUT/gap-warning"`.
The [pre-commit diagnostic](docs/verification/20261129_g6_gap_warning_v1/README.md) separates
the headway change visible in past driving from a change in the user's headway loss.

To test one budget-neutral clarification against DQ1 and a defer-only control, run
`python3 scripts/run_g6_clarify_once.py --archive "$ARCHIVE" --output "$OUT/clarify-once"`.
The [paired clarification results](docs/verification/20261129_g6_clarify_once_v1/README.md)
separate the value of asking from the effect of withholding the update.

For the locked nine-unit fresh development replication, prepare the roster first,
then run against the same plan (new output directories only):

```bash
python3 scripts/run_g6_clarify_fresh.py prepare --archive "$ARCHIVE" --plan "$OUT/plan"
python3 scripts/run_g6_clarify_fresh.py run --archive "$ARCHIVE" --plan "$OUT/plan" --output "$OUT/execution"
```

The [fresh development results](docs/verification/20261129_g6_clarify_fresh_v1/README.md)
report both the gain over deferral and the missed beneficial updates relative to DQ1.
