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

The checkpoint includes the Python implementation, tests, example configuration,
method specifications and the R4 writer modules. A fresh checkout can inspect
the development CLI and run focused offline tests with the project environment
(CPython 3.12 for connection-stage diagnostics).

```bash
python -B scripts/run_g6_cloud_development.py --help
PYTHONPATH=src python -B -m unittest discover -s tests -p 'test_g6_transport_observer.py'
```

Full G6 validation also reads the local acceptance registry, holdout and
exposure inputs, and sealed historical evidence. Restore the version-matched
`docs/plans/`, `docs/verification/` and `docs/audits/` trees from the original
evidence workspace at their repository-relative paths before using the
acceptance commands below. Historical report links refer to that workspace.
The R4 writer contract itself needs the original
`docs/verification/20261126_g6_window_writer_shadow_v1/runs/ledger-verified/binding.json`.
Its digest is recorded in the writer manifest. Treat historical batch
authorizations as consumed. Verify the restored evidence with the gate checker.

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
