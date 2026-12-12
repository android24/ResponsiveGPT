"""Restore only requalified records; preserve the original code and outcome evidence."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path

here=Path(__file__).resolve().parent
root=here.parents[2]
reg=root/"docs/plans/20261028_execution/acceptance-registry.json"
m=here/"manifest.json"
def digest(p):
    return sha256(p.read_bytes()).hexdigest()
def read(p):
    return json.loads(p.read_bytes())
manifest=read(m)
for k,v in manifest["files"].items():
    assert digest(here/k)==v,k
for group in ("implementation","native_plan","raw"):
    for k,v in manifest[group].items():
        assert digest(root/k)==v,k
review=read(here/"verification.json")
assert review["new_external_calls"]==0 and not review["new_unit_executed"] and len(review["arms"])==5
assert "Ran 46 tests" in (here/"regression-final.log").read_text() and (here/"regression-final.log").read_text().rstrip().endswith("OK")
originals=read(here/"prior-pass-records.json")
notes={
    "DEV-01":"五臂公开工程夹具逐帧对齐旧动作、风险与物理结果；4500帧和1500次冻结检查，快慢发送与账本一致。",
    "DEV-02":"第二单位独立重算目标和三个场景指纹，核对完整排除索引；固定首抽，禁止与普通作用域混用或替换顺序。",
    "DEV-03":"原评价源码未改，五臂冻结评分与旧版逐项相同。相关物理评价、必要制动、缺失和冻结时钟测试通过。",
    "DEV-07":"旧版真实停批和未决用量保留，第二单位未启动。归档沙箱失败和断网夹具复测；未把工程结果作为科学支持。"}
registry=read(reg)
s=next(s for s in registry["stages"] if s["id"]=="G6")
now=datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
link=dict(path=str(m.relative_to(root)),sha256=digest(m))
for prior in originals:
    current=next(r for r in s["evidence_records"] if r["criterion_id"]==prior["criterion_id"])
    assert current["result"]=="HOLD" and prior["result"]=="PASS"
    changed={k for k,v in prior["code_sha256"].items() if digest(root/k)!=v}
    assert changed=={"src/responsivegpt/application/g6_cloud_contract.py","src/responsivegpt/interface/g6_cloud_development.py"}
    current.update(prior,result="PASS",assessed_at=now,reviewed_by="Codex native admission and offline differential review",
                   notes=notes[current["criterion_id"]],artifacts=prior["artifacts"]+[link],
                   code_sha256=prior["code_sha256"]|manifest["implementation"])
s["development_evidence_bundles"].append(dict(**link,members=len(manifest["files"]),scope=manifest["scope"]))
s["current_development_decision"]["next_work_package"]=(
    "Native offline second-unit admission passed. Obtain independently verifiable applicable all-inclusive account rates and a non-overridable USD 100 spending stop before qualifying paid clearance. No approval, retry, scheduling or G7 launch.")
registry["updated_at"]=now
reg.write_text(json.dumps(registry,indent=2,ensure_ascii=False)+"\n")
