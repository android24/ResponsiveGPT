"""Persist bounded semantic review evidence; local synthetic inputs only."""
import ast
import csv
import hashlib
import json
from copy import deepcopy
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))


def save(name, obj):
    with (OUT / name).open("x") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


def main():
    from responsivegpt.application.layered_profile_learner import LayeredProfileLearner
    from responsivegpt.domain.triggers import TriggerEvent
    profile = json.loads((ROOT / "src/responsivegpt/data/profiles/aggressive.json").read_text())
    original = deepcopy(profile)
    learner = LayeredProfileLearner()
    triggers = [TriggerEvent(trigger_id="audit-risk-only-" + layer,
                            trigger_type="risk_threshold", level="frame", source="synthetic_risk",
                            activated=True, score=1.0, reason="No preference feedback supplied",
                            action="apply_guardrail", action_value=1.0, target_layer=layer)
                for layer in ("global", "longitudinal")]
    for _ in range(20):
        profile = learner.apply(profile, triggers, {}, {})
    save("risk-only-probe.json", {
        "scope": "Synthetic current-learner diagnostic, not a scientific experiment or full-service acceptance",
        "user_preference_feedback_count": 0, "calls": 20,
        "before": {"risk_sensitivity": original["global"]["risk_sensitivity"],
                   "preferred_time_headway": original["longitudinal"]["preferred_time_headway"]},
        "after": {"risk_sensitivity": profile["global"]["risk_sensitivity"],
                  "preferred_time_headway": profile["longitudinal"]["preferred_time_headway"]},
        "persistent_profile_changed_without_preference_feedback": original != profile,
        "qualifier": "Trigger IDs repeated deliberately; no exactly-once feedback acceptance is asserted.",
    })
    paths = [
        "AGENTS.md", "README.md", "scripts/check_route_acceptance.py",
        "docs/plans/20261028_execution/README.md",
        "docs/plans/20261028_execution/acceptance-criteria.csv",
        "docs/plans/20261028_execution/acceptance-registry.json",
        "docs/plans/20261028_execution/protocol-freeze.json",
        "docs/plans/20261028_execution/scope-alignment-review.md",
        "docs/plans/20261028_execution/claim-evidence-plan.md",
        "docs/plans/20261028_execution/legacy-results-disposition.csv",
        "docs/plans/20261028_execution/execution-log.md",
        "docs/plans/20261026_personalized_agent/OVERALL_CLOSED_LOOP_20261028.md",
        "docs/plans/20261026_personalized_agent/phase5-handoff.md",
        "src/responsivegpt/application/service.py",
        "src/responsivegpt/application/layered_profile_learner.py",
        "src/responsivegpt/application/trigger_manager.py",
        "src/responsivegpt/application/planning_service.py",
        "src/responsivegpt/application/planning_schema.py",
        "src/responsivegpt/infrastructure/profile_repo.py",
        "src/responsivegpt/infrastructure/profile_loader.py",
        "src/responsivegpt/infrastructure/llm_jiekou.py",
        "src/responsivegpt/evaluation/run_logger.py",
        "src/responsivegpt/evaluation/planning_quality.py",
        "src/responsivegpt/interface/runner_core.py",
        "src/responsivegpt/experiments/report_writer.py",
        "src/responsivegpt/experiments/validate_runs.py",
        "src/responsivegpt/application/dilu_closed_loop.py",
    ]
    source_records = {p: {"sha256": hashlib.sha256((ROOT / p).read_bytes()).hexdigest()}
                      for p in paths}
    signatures = {}
    for p, method in (("src/responsivegpt/application/service.py", "step"),
                      ("src/responsivegpt/application/planning_service.py", "plan")):
        tree = ast.parse((ROOT / p).read_text())
        signatures[p] = [{"line": n.lineno, "method": n.name,
                          "parameters": [a.arg for a in n.args.args + n.args.kwonlyargs]}
                         for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == method]
    candidates = {"task-contract.md", "method-spec-frozen.md", "preference-contract.md",
                  "simulator-contract.md", "prior-exposure-manifest.json", "feedback_contract.py", "preference_state.py"}
    found = [str(p.relative_to(ROOT)) for folder in ("src", "docs", "tests")
             for p in (ROOT / folder).rglob("*") if p.name in candidates]
    save("reviewed-sources.json", {"reviewer": "Codex / single-agent completion audit",
                                   "source_sha256": source_records, "method_signatures": signatures,
                                   "expected_artifact_name_search": {"searched_names": sorted(candidates), "found": found,
                                                                      "note": "Name search supplements protocol/code review; names alone do not establish absence of a capability."}})
    criteria = list(csv.DictReader((ROOT / "docs/plans/20261028_execution/acceptance-criteria.csv").open()))
    notes = {
        "G0": "原3项PASS保留；11份既有artifact哈希一致，当前329测试、源码及历史矩阵复核一致。",
        "G1": "有方法背景草案，无已冻结任务/方法契约或本阶段验收记录；G1必需9字段全部null。",
        "G2": "依赖G1未通过；缓存和时钟反例仍复现；主线逐请求持久化及三层结果资格尚无验收证据。",
        "G3": "依赖未通过；风险流改变长期画像、scene覆盖仍复现；身份/去重/临时意图/原子提交未形成受验收生命周期。",
        "G4": "依赖未通过；planning当前是风险预测schema与driver_type/feedback输入；无新偏好提案验证提交证据。",
        "G5": "依赖未通过；现有env.step属于独立DiLu链，无full service纵向控制闭环与隐藏模拟目标验收轨迹。",
        "G6": "依赖未通过；正式24字段全部null，无新路线开发结果/主比较/阈值/样本及正式manifest冻结。",
        "G7": "G6未通过；17个历史矩阵全部按既有处置不具新偏好主结果资格，无新正式运行验收。",
        "G8": "依赖未通过；C1-C5均NOT_EVALUATED，无新路线主张与正式结果闭环；本次未审阅稿件正文。",
    }
    with (OUT / "criterion-review.csv").open("x", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["id", "stage", "requirement", "registry_stage_status", "registered_pass", "review_conclusion"])
        w.writeheader()
        for c in criteria:
            w.writerow({"id": c["id"], "stage": c["stage"], "requirement": c["requirement"],
                        "registry_stage_status": "PASS" if c["stage"] == "G0" else "NOT_STARTED",
                        "registered_pass": c["stage"] == "G0", "review_conclusion": notes[c["stage"]]})
    print(json.dumps({"criteria_reviewed": len(criteria), "registered_pass": 3,
                      "candidate_named_artifacts_found": found,
                      "risk_only_profile_change": original != profile}, ensure_ascii=False))


if __name__ == "__main__":
    main()
