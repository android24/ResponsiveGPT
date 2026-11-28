"""Register a code review without promoting any acceptance stage, then seal."""
from datetime import datetime
from zoneinfo import ZoneInfo
import json
from pathlib import Path
import re
import subprocess

from run_checks import HERE, ROOT, sha, write

if (HERE / "manifest.json").exists():
    raise RuntimeError("Audit is sealed; use a new version")

reviewed = """
src/responsivegpt/application/service.py
src/responsivegpt/application/layered_profile_learner.py
src/responsivegpt/application/trigger_manager.py
src/responsivegpt/application/trigger_state.py
src/responsivegpt/application/guardrails.py
src/responsivegpt/application/planning_service.py
src/responsivegpt/application/planning_memory.py
src/responsivegpt/application/planning_policy.py
src/responsivegpt/application/planning_schema.py
src/responsivegpt/application/budget_governor.py
src/responsivegpt/application/case_memory.py
src/responsivegpt/application/action_contract.py
src/responsivegpt/application/online_inputs.py
src/responsivegpt/application/dilu_protocol.py
src/responsivegpt/application/dilu_closed_loop.py
src/responsivegpt/domain/models.py
src/responsivegpt/domain/logic.py
src/responsivegpt/domain/ports.py
src/responsivegpt/infrastructure/profile_repo.py
src/responsivegpt/infrastructure/profile_loader.py
src/responsivegpt/infrastructure/json_disk_cache.py
src/responsivegpt/infrastructure/llm_jiekou.py
src/responsivegpt/infrastructure/anthropic_messages.py
src/responsivegpt/infrastructure/module_factory.py
src/responsivegpt/infrastructure/hybrid_retriever.py
src/responsivegpt/infrastructure/embed_ollama.py
src/responsivegpt/rag/rag_orchestrator.py
src/responsivegpt/interface/runner_core.py
src/responsivegpt/interface/experiment_builder.py
src/responsivegpt/interface/llm_call_policy.py
src/responsivegpt/interface/adapters/highd_clip_sequence_adapter.py
src/responsivegpt/interface/adapters/ind_scene_sequence_adapter.py
src/responsivegpt/interface/adapters/traffic_observation.py
src/responsivegpt/evaluation/run_logger.py
src/responsivegpt/evaluation/planning_quality.py
src/responsivegpt/evaluation/safety_metrics/frame_metrics.py
src/responsivegpt/evaluation/safety_metrics/risk_index.py
src/responsivegpt/evaluation/safety_metrics/future_risk.py
src/responsivegpt/evaluation/safety_metrics/spatial_metrics.py
src/responsivegpt/evaluation/safety_metrics/utils.py
src/responsivegpt/evaluation/safety_metrics/alignment.py
src/responsivegpt/evaluation/safety_metrics/episode_metrics.py
src/responsivegpt/evaluation/safety_metrics/behavior_metrics.py
src/responsivegpt/experiments/run_matrix.py
src/responsivegpt/experiments/validate_runs.py
src/responsivegpt/experiments/experiment_fingerprint.py
src/responsivegpt/experiments/aggregate_runs.py
src/responsivegpt/experiments/aggregate_shards.py
src/responsivegpt/experiments/statistical_tests.py
src/responsivegpt/experiments/weighted_estimator.py
tests/test_experiment_integrity.py
tests/test_action_workflow.py
tests/test_planning_freshness.py
""".split()
write("reviewed-sources.json", {"coverage": "full or partial direct reads plus targeted searches; not exhaustive",
    "files": [{"path": p, "sha256": sha(ROOT / p)} for p in reviewed]})

report = (HERE / "README.md").read_text()
# Make every full source-location reference clickable in the desktop app.
report = re.sub(r"`(src/[^`]+\.py):(\d+)`", lambda m:
                f"[{m[1]}:{m[2]}]({ROOT / m[1]}:{m[2]})", report)
(HERE / "README.md").write_text(report)
matches = list(re.finditer(r"^### (F\d+) · (P[12])([^\n]*)", report, re.M))
probes = json.loads((HERE / "probe-results.json").read_text())
support = [
    ["shard_zero"], ["frozen_profile"], ["risk_changes_preference", "model_self_tuning"],
    ["guardrails_not_enforced"], ["feedback_negation_and_replay"], ["profile_interrupted_write"],
    ["missing_usage", "resume_without_checkpoint"], ["planning_cache_cross_model"], ["empty_decision"],
    ["unknown_metrics"], ["overlay_hides_learning"], ["truncated_future_window"], ["reaction_clock"],
    ["dry_run_unknown_vru", "dry_run_csv"], ["run_directory_collision"],
    ["method_mixing"], ["percentile_averaging"]]
assert len(matches) == 17
assert len(probes) == 18
findings = []
for i, m in enumerate(matches):
    body = report[m.end():matches[i+1].start() if i+1 < len(matches) else report.index("## 架构判断")]
    locations = re.findall(r"\[(src/[^\]]+):(\d+)\]", body)
    for path, line in locations:
        assert 1 <= int(line) <= len((ROOT / path).read_text().splitlines())
    findings.append({"id": m[1], "priority": m[2], "title": m[3].strip(" ·"),
        "evidence": "probe-results.json" if i < 15 else "aggregation-probes.json",
        "evidence_keys": support[i], "locations": [{"path": p, "line": int(n)} for p, n in locations],
        "review_result": "CONFIRMED_SYNTHETIC_COUNTEREXAMPLE",
        "scope_note": "historical utility only; no automatic work item" if i >= 15 else
                      "conditional on actually selected component; no stage promotion"})
write("findings.json", findings)

command_prefix = "PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python docs/audits/20261107_independent_code_v1/"
write("commands.json", {"identity": "source-snapshot.json; audit scripts sealed by manifest.json",
    "commands": [
        {"command": command_prefix + "run_checks.py snapshot", "exit_code": 0},
        {"command": command_prefix + "run_checks.py gates", "exit_code": 0, "output": "gate-checks.json"},
        {"command": command_prefix + "run_checks.py tests", "exit_code": 1,
         "output": "initial-offline-tests.log", "note": "initial harness version before tests namespace binding"},
        {"command": command_prefix + "run_checks.py tests", "exit_code": 0, "output": "offline-tests.log"},
        {"command": "PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python docs/audits/20261107_independent_code_v1/probes.py",
         "exit_code": 1, "output": "initial-probe-failure.json", "note": "first run exposed optional-VRU bug"},
        {"command": "PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python docs/audits/20261107_independent_code_v1/probes.py",
         "exit_code": 0, "output": "probe-results.json"},
        {"command": "PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python docs/audits/20261107_independent_code_v1/aggregation_probes.py",
         "exit_code": 0, "output": "aggregation-probes.json"},
        {"command": command_prefix + "finalize.py", "exit_code": "see verification.json and manifest.json"}
    ]})

stamp = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()
registry_path = ROOT / "docs/plans/20261028_execution/acceptance-registry.json"
registry = json.loads(registry_path.read_text())
before_stages = registry["stages"]
before_claims = registry["scientific_claims"]
artifacts = [{"path": str((HERE / n).relative_to(ROOT)), "sha256": sha(HERE / n)}
             for n in ["README.md", "findings.json", "probe-results.json", "aggregation-probes.json",
                       "offline-tests.json", "source-snapshot.json", "reviewed-sources.json"]]
assert not any(r.get("audit_id") == HERE.name for r in registry.get("code_audits", []))
registry.setdefault("code_audits", []).append({"audit_id": HERE.name, "assessed_at": stamp,
    "reviewed_by": "Codex / single-agent independent source review", "result": "FINDINGS_NO_STAGE_PROMOTION",
    "finding_count": 17, "synthetic_counterexample_count": 20,
    "notes": "重新沿代码追踪并复现；329离线测试通过但17项问题由20个合成反例确认。未改业务代码、旧证据、标准或协议，不新增人工标注/模型实验/历史补跑任务。",
    "artifacts": artifacts})
registry["updated_date"] = "2026-11-07"
registry_path.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n")

log_path = ROOT / "docs/plans/20261028_execution/execution-log.md"
with log_path.open("a") as f:
    f.write("\n## 2026-11-07 · 独立代码与架构审查（不推进阶段）\n\n"
            "- 用户要求脱离既有结论重新严格审查工程；沿入口、状态、调用、恢复与评价实际追踪，未实施业务修复。\n"
            "- 审计ID：20261107_independent_code_v1；17项已复现问题，20个合成反例。329项既有离线测试0failure/error/skip；真实socket连接被阻断。初次测试导入失败和首次dry_run探针失败均保留。\n"
            "- 重点：零号分片失效且多层校验同错、冻结画像仍写、风险/自提调参直接改长期状态、护栏未验证动作、反馈无身份与否定误判、画像截断写、未知usage与恢复清证据、规划缓存跨模型、空输出默认低风险、unknown风险统计为安全。其余条件性/历史工具问题见报告，不自动加入主线门禁。\n"
            "- 161业务Python源码、21测试、4脚本身份封存；审查阅读范围明确记录，不宣称逐行穷尽全部代码。所有原始合成证据、命令、失败记录及SHA-256见新目录manifest.json。报告SHA-256：" + sha(HERE / "README.md") + "。\n"
            "- 实际命令：run_checks.py snapshot/gates/tests、probes.py、aggregation_probes.py、finalize.py，完整前缀/退出码见commands.json；门禁默认/before G1预期通过、before G2预期拒绝。\n"
            "- G0原审计PASS保留；G1—G8及C1—C5不变；无新增PASS，无冻结变更。未改业务代码/测试/历史结果/旧审计，未读取业务数据或NAS，未调用付费模型、训练或实验矩阵。\n")

source_before = json.loads((HERE / "source-snapshot.json").read_text())
old_before = json.loads((HERE / "prior-audit-snapshot.json").read_text())
source_changes = [p for p, h in source_before.items() if sha(ROOT / p) != h]
old_changes = [p for p, h in old_before.items() if sha(ROOT / p) != h]
gate_results = []
for suffix, expected in [([], 0), (["--before", "G1"], 0), (["--before", "G2"], 2)]:
    cmd = ["python3", "scripts/check_route_acceptance.py", *suffix]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == expected, r.stdout + r.stderr
    gate_results.append({"command": cmd, "exit_code": r.returncode, "stdout": r.stdout, "stderr": r.stderr})
after = json.loads(registry_path.read_text())
assert before_stages == after["stages"] and before_claims == after["scientific_claims"]
assert not source_changes and not old_changes
control_before = json.loads((HERE / "control-inputs.json").read_text())
control_changes = [p for p, h in control_before.items() if sha(ROOT / p) != h]
assert set(control_changes) == {str(registry_path.relative_to(ROOT)), str(log_path.relative_to(ROOT))}
write("verification.json", {"assessed_at": stamp, "result": "AUDIT_EVIDENCE_VERIFIED_NOT_ENGINEERING_PASS",
    "business_source_tests_scripts_unchanged": not source_changes, "source_file_count": len(source_before),
    "prior_audit_files_unchanged": not old_changes, "prior_audit_file_count": len(old_before),
    "stage_states_and_original_evidence_unchanged": True, "claims_unchanged": True,
    "control_file_changes": control_changes, "gates": gate_results,
    "final_registry_sha256": sha(registry_path), "final_execution_log_sha256": sha(log_path),
    "offline_test_result": json.loads((HERE / "offline-tests.json").read_text()),
    "finding_count": len(findings), "counterexample_count": 20,
    "reviewed_file_count": len(reviewed)})
write("manifest.json", {"schema_version": 1, "audit_id": HERE.name, "sealed_at": stamp,
    "hash_algorithm": "SHA-256", "scope": "all audit files except manifest itself; append no further evidence to this version",
    "files": {str(p.relative_to(HERE)): sha(p) for p in sorted(HERE.rglob("*"))
              if p.is_file() and p.name != "manifest.json" and "__pycache__" not in p.parts}})
print(json.dumps({"findings": len(findings), "counterexamples": 20, "reviewed_files": len(reviewed),
                  "source_unchanged": True, "prior_audits_unchanged": True,
                  "manifest_sha256": sha(HERE / "manifest.json")}))
