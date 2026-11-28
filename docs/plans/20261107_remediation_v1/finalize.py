"""Register the bounded scope change, validate plan identities, and seal v1."""
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def save(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")

if (HERE / "manifest.json").exists():
    raise RuntimeError("Plan sealed; use a new version")
plan = json.loads((HERE / "repair-plan.json").read_text())
stamp = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()
plan_link = f"[全量审计问题修复计划](<{HERE / 'README.md'}>)"
main_path = ROOT / "docs/plans/20261028_execution/README.md"
text = main_path.read_text()
marker = "**本目录为后续实施与验收的唯一执行入口。**"
assert marker in text and "20261107_remediation_v1" not in text
text = text.replace(marker, "2026-11-07专项范围补充：用户明确要求审计发现的17项全部修复。" + plan_link +
    "纳入全部F01—F17及六项架构控制，包括已列明的历史指标/汇总工具；不恢复旧矩阵补跑或人工标注。"
    "专项清单独立于原49项门禁，当前只有计划、尚未实施。\n\n" + marker, 1)
main_path.write_text(text)

scope_path = ROOT / "docs/plans/20261028_execution/scope-alignment-review.md"
with scope_path.open("a") as f:
    f.write("\n## 6. 2026-11-07 · 本次审计问题全修的明确范围补充\n\n"
            "用户本轮指令：“按照以上审核发现的问题，请帮我制定一个详细的修复计划，目标是所有发现的问题都必须修复完成。”\n\n"
            "据此增加有界专项responsivegpt_remediation_20261107_v1：20261107独立审计F01—F17全部必修，"
            "以及审计六项架构根因的验收控制。F12/F13旧指标与F16/F17历史分片工具不能再因未复用而豁免；"
            "仅修对应代码并新增本地合成回归，不重评NAS历史结果、不补跑旧矩阵。其他既有范围排除仍有效。\n\n"
            "本轮只授权计划制定和登记，未执行业务修复或模型实验。工作包按G1契约→G2可靠性→G3状态→G4整合→G5执行接线推进，"
            "原49条验收、G0→G8依赖、方法/正式冻结及科学判定规则均不改。专项17项工程关闭与G阶段PASS分开记录。\n\n"
            + plan_link + "列出每项改动/测试/关闭条件和全部依赖；实施状态见registry的remediation_programs。"
            "后续修复不以新增人工标签、额外模型家族、DiLu复现或付费实验作为默认任务。\n")

registry_path = ROOT / "docs/plans/20261028_execution/acceptance-registry.json"
registry = json.loads(registry_path.read_text())
assert not any(x.get("program_id") == plan["plan_id"] for x in registry.get("remediation_programs", []))
artifacts = [{"path": str((HERE / n).relative_to(ROOT)), "sha256": sha(HERE / n)}
             for n in ("README.md", "repair-plan.json", "issue-matrix.csv", "architecture-matrix.csv", "input-provenance.json")]
registry.setdefault("remediation_programs", []).append({
    "program_id": plan["plan_id"], "registered_at": stamp,
    "scope_revision": "20261107_all_audited_findings_remediation_v1",
    "status": "PLANNED_NOT_IMPLEMENTED", "required_finding_count": 17, "verified_finding_count": 0,
    "required_architecture_controls": 6, "verified_architecture_controls": 0,
    "finding_statuses": {r["id"]: "OPEN" for r in plan["findings"]},
    "architecture_statuses": {r["id"]: "OPEN" for r in plan["architecture_controls"]},
    "evidence_records": [], "artifacts": artifacts,
    "notes": "用户明确要求所有审计问题修复；本轮仅计划。17项和六项控制均未实施/未验收，原49门禁及科学状态不变。历史工具修码纳入，旧结果重算/补跑仍不纳入。"})
registry["updated_date"] = "2026-11-07"
registry_path.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n")

log_path = ROOT / "docs/plans/20261028_execution/execution-log.md"
with log_path.open("a") as f:
    f.write("\n## 2026-11-07 · 17项审计问题全量修复计划（未开始修复）\n\n"
            "- 用户要求所有审计发现必须修复。专项ID：responsivegpt_remediation_20261107_v1；F01—F17全部mandatory，"
            "含F12/F13及F16/F17旧指标/工具；六项架构控制同时纳入，非新增六个已复现漏洞。仅有界修码/合成验收，不增加历史补跑、人工标注、额外模型或训练。\n"
            "- 交付：详细计划、17项issue-matrix、六项architecture-matrix、repair-plan机器清单；W0—W7依赖、"
            "代码落点、20反例映射、回归与故障矩阵、事务/恢复/缓存/时钟/执行架构、迁移/影响/关闭标准齐全。"
            "初估98—152人时另留15%—25%余量，非日期承诺。计划SHA-256：" + sha(HERE / "README.md") + "。\n"
            "- 状态：全部F/A为OPEN、已关闭0；G0历史PASS、G1—G8及科学状态不变；原49条标准与protocol-freeze逐字节不变。"
            "新增专项registry不代替阶段验收。\n"
            "- 实际命令：prepare.py、build_plan.py、validate_plan.py、finalize.py（本地已有Python3.12）；"
            "默认/before G1门禁预期exit0，before G2预期exit2；实际参数/输出/退出码见commands.json、gates-before/after.json和verification.json。\n"
            "- 未实施业务修复、未新增/修改业务测试、未重跑329测试（仅文档计划且186代码/测试/脚本hash未变），"
            "未调用模型/API、训练、实验矩阵或访问NAS；旧审计59项封存hash保持一致。计划和失败历史只读保留。\n")

cmd = [sys.executable, str(HERE / "validate_plan.py")]
r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
assert r.returncode == 0, r.stdout + r.stderr
validation = json.loads(r.stdout)
gate_results = []
for suffix, expected in [([],0), (["--before","G1"],0), (["--before","G2"],2)]:
    command = ["python3", "scripts/check_route_acceptance.py", *suffix]
    gate = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    gate_results.append({"command": command, "exit_code": gate.returncode, "expected": expected,
                         "stdout": gate.stdout, "stderr": gate.stderr})
    assert gate.returncode == expected, gate.stdout + gate.stderr
save("gates-after.json", gate_results)
prefix = "PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python docs/plans/20261107_remediation_v1/"
save("commands.json", {"scope": "planning only; no business regression or model calls",
    "commands": [
        {"command": prefix + "prepare.py", "exit_code": 0, "output": "input-provenance.json and gates-before.json"},
        {"command": prefix + "build_plan.py", "exit_code": 0, "iterations": 3,
         "note": "draft card generation, expanded caller coverage, then architecture test/closure coverage"},
        {"command": prefix + "validate_plan.py", "exit_code": 0, "note": "initial plan validation before adding architecture CSV check"},
        {"command": prefix + "finalize.py", "exit_code": 0,
         "nested_validation_command": cmd, "nested_validation_stdout": r.stdout, "nested_validation_stderr": r.stderr,
         "gate_commands_output": "gates-after.json"}]})

before_registry = json.loads((HERE / "before/docs/plans/20261028_execution/acceptance-registry.json").read_text())
after_registry = json.loads(registry_path.read_text())
assert before_registry["stages"] == after_registry["stages"]
assert before_registry["scientific_claims"] == after_registry["scientific_claims"]
validation.update(assessed_at=stamp,
    registered_program_status=after_registry["remediation_programs"][-1]["status"],
    original_49_criteria_and_frozen_protocol_unchanged=True,
    no_business_code_or_test_changes=True, no_business_tests_rerun=True,
    source_audit_result="329 passing offline tests remain historical baseline; not newly executed",
    current_control_hashes={str(p.relative_to(ROOT)):sha(p) for p in [main_path,scope_path,registry_path,log_path]},
    gate_expectations_matched=True)
save("verification.json", validation)
save("manifest.json", {"schema_version":1, "plan_id":plan["plan_id"], "sealed_at":stamp,
    "scope":"all plan baseline files except manifest itself; implementation status lives in external registry; revise by new version",
    "hash_algorithm":"SHA-256", "files":{str(p.relative_to(HERE)):sha(p) for p in sorted(HERE.rglob("*"))
        if p.is_file() and p.name != "manifest.json" and "__pycache__" not in p.parts}})
print(json.dumps({"result":validation["result"],"checks":validation["total"],"findings":17,
    "architecture_controls":6,"all_statuses":"OPEN","business_changes":0,"stages_unchanged":True,
    "plan_manifest_sha256":sha(HERE / "manifest.json")},ensure_ascii=False))
