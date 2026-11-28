import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "docs/plans/20261028_execution"
HERE = Path(__file__).resolve().parent
PLAN = ROOT / "docs/plans/20261126_g6_feedback_window_r2_v1"


def read(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ref(path):
    return {"path": path.relative_to(ROOT).as_posix(), "sha256": sha(path)}


registry_path = BASE / "acceptance-registry.json"
registry = read(registry_path)
before = read(HERE / "before/acceptance-registry.json")
assert registry["stages"] == before["stages"]
assert registry["scientific_claims"] == before["scientific_claims"]
assert (BASE / "acceptance-criteria.csv").read_bytes() == (HERE / "before/acceptance-criteria.csv").read_bytes()
assert (BASE / "protocol-freeze.json").read_bytes() == (HERE / "before/protocol-freeze.json").read_bytes()
g6 = registry["stages"][6]
decision = g6["current_development_decision"]
assert decision["status"] == "NO_GO_FORMAL_CURRENT_EVIDENCE"
assert decision["method_design_review"]["status"] == "R1_COMPLETE_R2_DESIGN_REQUIRED"
assert "method_spec_candidate" not in decision
assert read(HERE / "manifest.json")["status"] == "SEALED"
assert read(PLAN / "manifest.json")["status"] == "SEALED"

decision["method_spec_candidate"] = {
    "status": "CANDIDATE_METHOD_SPEC_COMPLETE_NOT_IMPLEMENTED",
    "plan": ref(PLAN / "README.md"),
    "plan_manifest": ref(PLAN / "manifest.json"),
    "production_source_changed": False,
    "simulations_or_tests_run": 0,
    "new_model_calls": 0,
}
decision["next_work_package"] = (
    "R3 source-impact review and offline implementation only after affected PASS evidence is explicitly invalidated"
)
g6.setdefault("development_evidence_bundles", []).append({
    **ref(HERE / "manifest.json"),
    "members": read(HERE / "manifest.json")["file_count"],
    "scope": "R2 non-executable v2 candidate method specification and offline acceptance contract",
})
registry["updated_at"] = datetime.now(timezone(timedelta(hours=8))).isoformat()
registry_path.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n")

with (BASE / "README.md").open("a") as stream:
    stream.write(
        "\n2026-11-26 G6 R2 [窗口级反馈可影响性 v2 候选规范]"
        "(../../verification/20261126_g6_feedback_window_r2_v1/README.md)："
        "定义目标盲、四次重复的15帧分支探针，按同单位重现误差和8 ULP形成epsilon，"
        "再以反馈方向与窗口行为量响应方向一致且超过epsilon作为资格条件；"
        "旧v1阈值/状态及2决策、2上下文共识保持不变。方法仅为候选，未实现/未实验/未调用模型；"
        "下一步R3须先登记实际受影响PASS失效项，DEV-04/05/06仍HOLD。\n"
    )
with (BASE / "execution-log.md").open("a") as stream:
    stream.write(
        "\n2026-11-26 G6 R2：完成窗口行为反馈 v2 候选方法规范和 FWV2-01—14 离线验收契约。"
        "资格规则为同一15帧确定性分支、baseline与反馈方向画像各重复两次；"
        "epsilon=max(两侧重复度量差,8 ULP)，方向响应必须与反馈一致且严格大于epsilon。"
        "这只是数值控制器局部资格，不是完整LLM因果效应。未选经验阈值、未实现、未执行仿真/测试或模型调用；"
        "active v1、acceptance criteria与protocol freeze不变。计划manifest SHA-256 "
        + sha(PLAN / "manifest.json") + "；证据manifest SHA-256 " + sha(HERE / "manifest.json")
        + "。下一项R3先完成PASS失效范围登记，再做离线实现。\n"
    )
print(json.dumps({
    "registry_updated": True,
    "G6": g6["status"],
    "formal_protocol_frozen": decision["formal_protocol_frozen"],
    "active_method": read(PLAN / "design-decision.json")["active_method_version"],
    "candidate_adopted": read(PLAN / "design-decision.json")["candidate_adopted"],
    "next_work_package": decision["next_work_package"],
    "plan_manifest_sha256": sha(PLAN / "manifest.json"),
    "evidence_manifest_sha256": sha(HERE / "manifest.json"),
}, ensure_ascii=False, indent=2))
