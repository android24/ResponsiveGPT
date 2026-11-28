import hashlib
import json
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "docs/plans/20261028_execution"
EVIDENCE = Path(__file__).resolve().parent
PLAN = ROOT / "docs/plans/20261126_g6_feedback_window_r1_v1"


def read(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ref(path):
    return {"path": path.relative_to(ROOT).as_posix(), "sha256": sha(path)}


registry_path = BASE / "acceptance-registry.json"
registry = read(registry_path)
before = read(EVIDENCE / "before/acceptance-registry.json")
criteria_path = BASE / "acceptance-criteria.csv"
freeze_path = BASE / "protocol-freeze.json"
assert registry["stages"][:6] == before["stages"][:6]
assert registry["stages"][7:] == before["stages"][7:]
assert registry["scientific_claims"] == before["scientific_claims"]
assert criteria_path.read_bytes() == (EVIDENCE / "before/acceptance-criteria.csv").read_bytes()
assert freeze_path.read_bytes() == (EVIDENCE / "before/protocol-freeze.json").read_bytes()
g6 = registry["stages"][6]
assert g6["status"] == "IN_PROGRESS"
decision = g6["current_development_decision"]
assert decision["status"] == "NO_GO_FORMAL_CURRENT_EVIDENCE"
assert decision["formal_N"] is None and decision["formal_protocol_frozen"] is False
assert decision["new_model_calls"] == 0 and decision["source_changes"] == 0
prior_decision = read(PLAN.parent / "20261125_g6_decision_v1/development-decision.json")
assert prior_decision["paid_calls_authorized"] is False
assert prior_decision["no_additional_model_calls"] == 0
assert read(EVIDENCE / "manifest.json")["status"] == "SEALED"
assert (PLAN / "manifest.json").is_file()
assert "method_design_review" not in decision

now = datetime.now(timezone(timedelta(hours=8))).isoformat()
decision["method_design_review"] = {
    "status": "R1_COMPLETE_R2_DESIGN_REQUIRED",
    "plan": ref(PLAN / "README.md"),
    "plan_manifest": ref(PLAN / "manifest.json"),
    "production_source_changed": False,
    "new_model_calls": 0,
}
decision["next_work_package"] = (
    "R2 versioned method specification and offline acceptance contract; retain v1 if hard preconditions fail"
)
bundle_ref = ref(EVIDENCE / "manifest.json")
g6.setdefault("development_evidence_bundles", []).append({
    **bundle_ref,
    "members": read(EVIDENCE / "manifest.json")["file_count"],
    "scope": "R1 source-backed feedback-window design review; no implementation or experiment",
})
registry["updated_at"] = now
registry_path.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n")

with (BASE / "README.md").open("a") as stream:
    stream.write(
        "\n2026-11-26 G6 R1 [即时可辨识性与行为窗口反馈审查]"
        "(../../verification/20261126_g6_feedback_window_r1_v1/README.md)："
        "确认 P1 反馈对应 3 秒/15 帧行为窗口，而 v1 eligibility 只比较起点即时最终加速度；"
        "25/25 个 held 样本加减参数动作相同，但窗口级影响仍未知。"
        "完成目标盲仿真分支资格探针设计候选，未确定新阈值，未改源码/冻结/历史记录，新增模型调用0。"
        "R1完成，R2需先解决分辨率、完整分支快照与失败语义；DEV-04/05/06继续HOLD。\n"
    )
with (BASE / "execution-log.md").open("a") as stream:
    stream.write(
        "\n2026-11-26 G6 R1：封存即时局部动作门控与3秒行为窗口反馈的设计审查。"
        "审查了反馈评价器、执行时钟、committer资格和固定控制器；25条held事件均有相同加减即时最终动作。"
        "这不证明窗口影响为零。提出目标盲、同窗口、相同外部输入和固定proposal schedule的仿真局部可影响性候选；"
        "尺度阈值未定，未改方法、代码、protocol-freeze或历史标签，未运行实验/测试/模型调用。"
        "计划manifest SHA-256 " + sha(PLAN / "manifest.json") + "；证据manifest SHA-256 "
        + sha(EVIDENCE / "manifest.json") + "。下一步R2方法规范和离线验收设计。\n"
    )
print(json.dumps({
    "registry_updated": True,
    "G6": g6["status"],
    "formal_protocol_frozen": decision["formal_protocol_frozen"],
    "next_work_package": decision["next_work_package"],
    "plan_manifest_sha256": sha(PLAN / "manifest.json"),
    "evidence_manifest_sha256": sha(EVIDENCE / "manifest.json"),
}, ensure_ascii=False, indent=2))
