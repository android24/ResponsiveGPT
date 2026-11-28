"""Substantive G1 review registration and method-only freeze; never runs W1."""
from datetime import datetime
from zoneinfo import ZoneInfo
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[4]
EXEC=ROOT/"docs/plans/20261028_execution"
if (HERE/"manifest.json").exists():raise RuntimeError("W0 sealed; use a new version")
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(n,x):(HERE/n).write_text(json.dumps(x,ensure_ascii=False,indent=2)+"\n")
def artifact(n):return {"path":str((HERE/n).relative_to(ROOT)),"sha256":sha(HERE/n)}
stamp=datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()

cmd=[sys.executable,str(HERE/"validate_contracts.py"),str(HERE/"contract-checks-seal.json")]
r=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True,env={**__import__("os").environ,"PYTHONDONTWRITEBYTECODE":"1"})
(HERE/"contract-checks-seal.stdout.log").write_text(r.stdout+r.stderr)
assert r.returncode==0,r.stdout+r.stderr
checks=json.loads((HERE/"contract-checks-seal.json").read_text())
assert checks["passed"]==checks["total"]==101

normative=["parameters.json","task-contract.md","state-feedback-contract.md","schemas.json","schema-cases.json",
    "risk-and-constraint-contract.md","controller-mapping.md","method-spec-frozen.md","evaluation-clock-and-missingness.md",
    "identity-and-recovery-contract.md","migration-contract.md","enabled-call-chain.json","prior-exposure-manifest.json",
    "near-neighbor-review.md","references.json","neighbor-differences.csv","engineering-validation-plan.json",
    "method-blueprint.md","method-spec.md","assumptions-and-risks.md","claim-evidence-map.md","phase5-handoff.md","design-decisions.md"]
save("contract-bundle.json",{"contract_version":"responsivegpt_preference_contract_v1",
    "method_version":"responsivegpt_risk_conditioned_feedback_v1","frozen_at":stamp,
    "scope":"method design and interfaces only; implementation and formal scientific protocol not frozen",
    "files":{n:sha(HERE/n) for n in normative}})

REVIEWS={
"MET-01":(["task-contract.md","state-feedback-contract.md","parameters.json","schemas.json"],
 "已实读四类结果及状态所有权：物理风险/合规/动作可行性/偏好独立，unknown保留；三维单位、边界、初值、允许更新和临时/长期状态分开。schemas及跨字段算例与该语义一致。",
 "只审设计，不证明现有service已遵守；旧risk_sensitivity不被偷换成新三维偏好。"),
"MET-02":(["state-feedback-contract.md","schemas.json","schema-cases.json","migration-contract.md"],
 "反馈有user/ID/目标决策/发生与到达时间/受控来源/scope/schema；去重、冲突ID、TTL、迟到版本、模型反思隔离和迁移明确。接口禁止向方法输入隐藏目标字段。",
 "模拟来源不是人类体验；实际事务与语言归因留W4/W5验证。"),
"MET-03":(["risk-and-constraint-contract.md","controller-mapping.md","parameters.json","enabled-call-chain.json"],
 "已逐公式核对非负速度积分、下一步最坏制动、停止距离/时距/速度/离散jerk共同约束及缺失处理；参数有量纲和版本。UPRI仅旧诊断，DRF/RSS为已有背景，不宣称等价或继承安全保证。",
 "模型假设局限双车一维与声明制动边界；A为空/未知只能best_effort/unknown，不能虚称安全成功。"),
"MET-04":(["method-spec-frozen.md","design-decisions.md","state-feedback-contract.md","parameters.json"],
 "已逐路径审查透明单反馈更新T与候选局部可辨识/跨context共识R；给出计算g、最小不同决策/情境、冲突暂缓、容量/过期、有界delta、显式偏好/临时意图和CAS伪代码，并列反例。解析检查发现并修正平顺阈值退化。",
 "二值门控可能仅属工程规则；算法未实现，创新和效果未证，后续与同样正确的透明方法比较。"),
"MET-05":(["enabled-call-chain.json","prior-exposure-manifest.json","task-contract.md","migration-contract.md"],
 "实际选定生成仿真而非三数据集；登记六个开发实例的程序/初态/seed/模拟身份，适配与开发评价按真实轨迹身份不重叠。旧17矩阵与既有recording保守归为曝光、不具新主结果资格；现有模块hash/角色/缺陷与未来模块明确分开。",
 "未重新读取NAS或逐recording盘点；因为旧数据未入新主链，该限制不伪装为未见。正式候选仅namespace，未生成/未封存，G6仍需实际划分。"),
"MET-06":(["controller-mapping.md","evaluation-clock-and-missingness.md","parameters.json","schemas.json"],
 "三维参数分别进入跟车项、离散舒适限幅和目标速度；候选/最终动作/实际速度变化可追溯。隐藏目标定义行为损失，舒适是上限而非要求增加jerk，评价窗预定且困难样本不得事后删；unknown不补0，源帧/秒/决策步分开。",
 "独立评价仍有生成器依赖风险；实际env.step闭环和真实模型效果留后续，不能由解析算例替代。"),
"MET-07":(["near-neighbor-review.md","neighbor-differences.csv","references.json","assumptions-and-risks.md","claim-evidence-map.md"],
 "定向核验RESPOND、DMW、SubjectiveRiskIRL、DriveCoT、DiLu、DRF、RSS原始来源；逐机制承认风险/偏好分离、长短期、记忆/CoT已有先例，候选区别限定反馈归因/有界状态整合，并给明确否定结果。",
 "不是穷尽新颖性检索或投稿保证；所有科学主张仍NOT_EVALUATED，不新增标注/训练/近邻数值复现。")}
reviews=[]
for cid,(docs,conclusion,limits) in REVIEWS.items():
    for n in docs:assert (HERE/n).is_file() and (HERE/n).stat().st_size>100
    reviews.append({"criterion_id":cid,"result":"PASS","scope":"G1 method/interface contract only",
        "reviewed_by":"Codex / single-agent substantive contract review","assessed_at":stamp,
        "content_review":conclusion,"limits":limits,"artifacts":[artifact(n) for n in docs],
        "actual_validation_command":cmd,"exit_code":r.returncode,
        "validation_artifact":artifact("contract-checks-seal.json"),"contract_bundle":artifact("contract-bundle.json")})
assert {r["criterion_id"] for r in reviews}=={f"MET-{i:02d}" for i in range(1,8)}
save("criterion-review.json",{"scope":"substantive design review, not runtime behavior acceptance","reviews":reviews})
with (HERE/"criterion-review.csv").open("w",newline="") as f:
    w=csv.DictWriter(f,fieldnames=["criterion_id","result","content_review","limits"]);w.writeheader()
    w.writerows({k:r[k] for k in w.fieldnames} for r in reviews)

freeze=json.loads((EXEC/"protocol-freeze.json").read_text())
assert not freeze["method_contract_frozen"] and not freeze["formal_protocol_frozen"]
def binding(name):return artifact(name)
freeze["status"]="METHOD_CONTRACT_FROZEN_ONLY"
freeze["method_contract_frozen"]=True
freeze["method_frozen_at"]=stamp
freeze["method_contract_bundle"]=binding("contract-bundle.json")
fields=freeze["fields"]
fields.update({"method_version":"responsivegpt_risk_conditioned_feedback_v1",
 "state_and_feedback_schema":{"schema":binding("schemas.json"),"semantics":binding("state-feedback-contract.md")},
 "risk_representation_and_source":{"model":"longitudinal_braking_constraint_v1","contract":binding("risk-and-constraint-contract.md"),"upri":"legacy diagnostic only"},
 "shared_constraint_contract":{"contract":binding("risk-and-constraint-contract.md"),"parameters":binding("parameters.json")},
 "preference_dimensions_units_bounds":{"parameters":binding("parameters.json"),"dimensions":["following_margin_s","comfort_jerk_mps3","progress_speed_mps"]},
 "candidate_update_rule":{"contract":binding("method-spec-frozen.md"),"implemented":False},
 "controller_mapping_and_fallback":{"contract":binding("controller-mapping.md"),"implemented":False},
 "endpoint_semantics":{"contract":binding("evaluation-clock-and-missingness.md"),"formal_primary_selection":"G6 pending"},
 "prior_exposure_and_split_policy":{"manifest":binding("prior-exposure-manifest.json"),"formal_holdout":"not generated or sealed"}})
for field in set(freeze["required_before_G6_pass"])-set(freeze["required_before_G1_pass"]):assert fields[field] is None
(EXEC/"protocol-freeze.json").write_text(json.dumps(freeze,ensure_ascii=False,indent=2)+"\n")

registry=json.loads((EXEC/"acceptance-registry.json").read_text())
g1=registry["stages"][1]
assert registry["stages"][0]["status"]=="PASS" and g1["status"]=="IN_PROGRESS"
g1["evidence_records"]=[]
for row in reviews:
    arts=[*row["artifacts"],row["validation_artifact"],row["contract_bundle"],artifact("criterion-review.json"),
          {"path":str((EXEC/"protocol-freeze.json").relative_to(ROOT)),"sha256":sha(EXEC/"protocol-freeze.json")}]
    seen=set();arts=[a for a in arts if not(a["path"] in seen or seen.add(a["path"]))]
    g1["evidence_records"].append({"criterion_id":row["criterion_id"],"result":"PASS","assessed_at":stamp,
        "reviewed_by":row["reviewed_by"],"notes":row["content_review"]+" 限制："+row["limits"],
        "artifacts":arts,"commands":[{"command":cmd,"exit_code":0}],
        "code_sha256":{str((HERE/"validate_contracts.py").relative_to(ROOT)):sha(HERE/"validate_contracts.py")},
        "implementation_state":"design_contract_only"})
g1["status"]="PASS"
registry["updated_date"]="2026-11-07"
program=registry["remediation_programs"][-1]
program["work_packages"]["W0"].update(status="VERIFIED",completed_at=stamp,
    notes="G1七项合同内容复核通过；101项schema/语义/解析检查，非业务修复验收。",
    artifacts=[artifact("README.md"),artifact("criterion-review.json"),artifact("contract-bundle.json"),artifact("contract-checks-seal.json")])
assert set(program["finding_statuses"].values())=={"OPEN"}
assert set(program["architecture_statuses"].values())=={"OPEN"}
(EXEC/"acceptance-registry.json").write_text(json.dumps(registry,ensure_ascii=False,indent=2)+"\n")

# Refresh live entry points; every previous value is preserved in before/.
root_readme=ROOT/"README.md"
shutil.copyfile(root_readme,HERE/"before"/"root-README.md")
text=root_readme.read_text()
start=text.index("As reviewed on 2026-11-02")
end=text.index("\n\nThe only execution entry",start)
text=text[:start]+("As of 2026-11-07, G0 (historical baseline audit) and G1 (method/interface\n"
    "contracts, W0) are PASS; G2-G8 have not been accepted. Method design is frozen\n"
    "as responsivegpt_risk_conditioned_feedback_v1; the formal experimental protocol\n"
    "is not frozen. C1-C5 remain NOT_EVALUATED. All 17 audited implementation\n"
    "issues remain OPEN. Business code is unchanged by W0.\n\n"
    "The [W0 contract bundle](docs/plans/20261028_execution/contracts/20261107_w0_v1/README.md)\n"
    "defines the selected deterministic longitudinal task, schemas, update rule,\n"
    "risk/control mapping, evaluation semantics, and exposure boundaries.")+text[end:]
text=text.replace("The next stage is G1: freeze the task, feedback/state semantics, risk source,\nbounded update algorithm, controller mapping, and exposure/split policy.",
    "The next stage is G2, beginning with remediation W1: selection, call/cache\nidentity, and unique run creation. W0 has not implemented the frozen method.")
text=text.replace("python3 scripts/check_route_acceptance.py --before G1","python3 scripts/check_route_acceptance.py --before G2")
root_readme.write_text(text)
main=EXEC/"README.md";text=main.read_text()
text=text.replace("当前只有计划、尚未实施。","W0契约已完成，17项业务修复尚未开始。")
text=text.replace("当前只完成G0审计；G1以后均未验收。","当前G0历史审计与G1/W0契约已通过；G2—G8未验收。")
text=text.replace("当前只完成G0审计；G1以后均未验收","当前G0历史审计与G1/W0契约已通过；G2—G8未验收")
text=text.replace("用户本次授权审计与制定计划，未启动后续业务改造或付费运行。", "2026-11-07用户已授权执行W0，完成方法/接口契约；该授权未启动W1业务修复或付费运行。")
text=text.replace("G0 PASS；G1–G8 NOT_STARTED。下一项是G1任务/方法契约，随后G2已知可靠性修复。方法、参数、正式样本与预算尚未冻结，不存在已可直接运行的正式run manifest。",
    "G0与G1 PASS；G2—G8 NOT_STARTED。W0方法与接口契约已冻结，实际实现未完成；正式实验协议、样本/模型预算仍未冻结。下一项G2/W1身份与选择可靠性修复。不存在可直接执行的正式run manifest。")
text=text.replace("下一项仍为G1，仅冻结", "W0已完成G1契约；下一项G2/W1。历史说明：仅冻结")
text+="\n\n2026-11-07 W0交付：[契约入口](<"+str(HERE/"README.md")+">)，七项内容评审与schema/算例证据齐全。G1 PASS仅覆盖方法契约，不关闭F01—F17，也不提供科学支持。\n"
main.write_text(text)
with (EXEC/"scope-alignment-review.md").open("a") as f:
    f.write("\n## 7. 2026-11-07 · W0执行授权与合同冻结\n\n用户指令：“按照上述内容，我们先开始W0工作包”。本次完成G1方法/接口契约与七项内容评审，选择双车纵向确定性生成仿真；不选旧交通recording进入新主结果。正式holdout/模型预算未冻结，不启动W1或付费调用。17项修复与六项架构控制仍OPEN。合同参数为有记录的工程设计值，非科学delta或安全非劣margin。后续更改合同须升版重验。\n")
with (EXEC/"execution-log.md").open("a") as f:
    f.write("\n## 2026-11-07 · W0 / G1方法与接口契约完成\n\n"
      "- 用户明确授权W0。单代理按Phase 5方法技能完成任务/状态反馈/风险约束/控制/评价时钟与缺失/身份恢复/迁移规范、15个schema定义、30个schema例、开发实例与旧17矩阵曝光登记、现有/待实现调用链、七个原始来源近邻比较及假设/反证交接。\n"
      "- 方法设计responsivegpt_risk_conditioned_feedback_v1首次冻结；9个G1必需字段及证据hash已填。MET-01—07逐条内容复核PASS，G1 PASS；G0原证据未改，G2—G8仍NOT_STARTED，C1—C5仍NOT_EVALUATED。正式冻结false，G6专属字段保持null。\n"
      "- 设计审查修正无作用seed假独立、jerk维度门控退化、停车实际加速度和迟到方向反馈归因，均在首次冻结前记录于design-decisions.md；没有模型/性能结果调参。\n"
      "- 实际命令：prepare.py、write_contracts.py、build_schemas.py、validate_contracts.py、review_and_freeze.py（/opt/anaconda3/bin/python，PYTHONDONTWRITEBYTECODE=1）。草案87、扩展98、最终101项合同检查通过；最终101项封存前重验通过，原结果全部保留。命令/退出码/身份见本批commands.json与manifest.json。\n"
      "- 限制：这些是schema/语义示例与独立解析算例，不是业务缺陷或env.step实现验收。161业务源码、21测试、4脚本未改；未重跑旧329测试、未读取NAS/私密配置或训练/调用模型；检索仅发送公开论文链接/标题，Nature入口失败改用PMC原文。\n"
      "- 专项W0 VERIFIED；全部17项F与六项A仍OPEN、已关闭0。下一项为G2/W1，未在本轮执行。\n")

# Check promoted G1, next-stage permission, and continuing block before G3.
gates=[]
for args,expected in [([],0),(["--require","G1"],0),(["--before","G2"],0),(["--before","G3"],2)]:
    command=["python3","scripts/check_route_acceptance.py",*args]
    gate=subprocess.run(command,cwd=ROOT,capture_output=True,text=True)
    gates.append({"command":command,"expected":expected,"exit_code":gate.returncode,"stdout":gate.stdout,"stderr":gate.stderr})
    assert gate.returncode==expected,gate.stdout+gate.stderr
save("gates-after.json",gates)
(EXEC/"current-status.json").write_text(gates[0]["stdout"])

baseline=json.loads((HERE/"before"/"acceptance-registry.json").read_text())
assert registry["stages"][0]==baseline["stages"][0]
assert registry["stages"][2:]==baseline["stages"][2:]
assert registry["scientific_claims"]==baseline["scientific_claims"]
provenance=json.loads((HERE/"input-provenance.json").read_text())
source=json.loads((ROOT/provenance["source_identity"]["path"]).read_text())
assert all(sha(ROOT/p)==h for p,h in source.items())
assert sha(EXEC/"acceptance-criteria.csv")==provenance["criteria_sha256"]
immutable=[]
for name,h in provenance["prior_immutable_manifests"].items():
    mf=ROOT/name;assert sha(mf)==h
    data=json.loads(mf.read_text())
    assert all(sha(mf.parent/p)==expected for p,expected in data["files"].items())
    immutable.append(name)
save("web-source-review.json",{"checked_date":"2026-11-07","queries":"public paper titles/identifiers only; no unpublished repository data sent",
    "successful_primary_sources":json.loads((HERE/"references.json").read_text())["sources"],
    "failure_retained":{"url":"https://www.nature.com/articles/s41467-020-18353-4","result":"500/inaccessible publisher authorization redirect","fallback":"https://pmc.ncbi.nlm.nih.gov/articles/PMC7525534/"}})
prefix="PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python "+str(HERE.relative_to(ROOT))+"/"
save("commands.json",{"commands":[
    {"command":prefix+"prepare.py","exit_code":0,"scope":"baseline/gate capture and G1 IN_PROGRESS"},
    {"command":prefix+"write_contracts.py","exit_code":0,"draft_iterations":3,"note":"first draft, documented analytic corrections, then trajectory identities"},
    {"command":prefix+"build_schemas.py","exit_code":0,"draft_iterations":3},
    {"command":prefix+"validate_contracts.py "+str((HERE/"contract-checks.json").relative_to(ROOT)),"exit_code":0,"checks":87,"status":"superseded_unfrozen_draft"},
    {"command":prefix+"validate_contracts.py "+str((HERE/"contract-checks-v2.json").relative_to(ROOT)),"exit_code":0,"checks":98,"status":"superseded_unfrozen_draft"},
    {"command":prefix+"validate_contracts.py "+str((HERE/"contract-checks-final.json").relative_to(ROOT)),"exit_code":0,"checks":101},
    {"command":prefix+"review_and_freeze.py","exit_code":0,"nested_validation_command":cmd,"validation_stdout":r.stdout,"validation_stderr":r.stderr}],
    "gate_logs":["gates-before.json","gates-after.json"],"source_identity":"input-provenance.json",
    "limits":"draft script/schema revisions before first freeze are not production source; only final sealed checks support acceptance"})
save("verification.json",{"result":"W0_G1_CONTRACT_ACCEPTED_NOT_RUNTIME_IMPLEMENTATION","assessed_at":stamp,
    "G1_criteria_passed":7,"contract_checks":101,"original_source_files_unchanged":186,
    "G0_original_evidence_unchanged":True,"G2_G8_not_started":True,"scientific_claims_unchanged":True,
    "F_and_A_all_OPEN":True,"formal_protocol_frozen":False,"G6_only_fields_all_null":True,
    "original_49_criteria_unchanged":True,"prior_immutable_manifests_verified":immutable,
    "zero_paid_calls":True,"zero_model_or_simulation_experiments":True,
    "note":"Only normative schemas, semantic fixtures and hand calculations executed; actual runtime and model behavior remain unimplemented",
    "live_control_hashes":{str(p.relative_to(ROOT)):sha(p) for p in [EXEC/"protocol-freeze.json",EXEC/"acceptance-registry.json",EXEC/"README.md",EXEC/"current-status.json",ROOT/"README.md",EXEC/"execution-log.md"]}})
save("manifest.json",{"schema_version":1,"contract_version":"responsivegpt_preference_contract_v1","sealed_at":stamp,
    "scope":"all W0 artifacts except this manifest; immutable, future method changes use new version",
    "files":{str(p.relative_to(HERE)):sha(p) for p in sorted(HERE.rglob("*")) if p.is_file() and p.name!="manifest.json" and "__pycache__" not in p.parts}})
print(json.dumps({"W0":"VERIFIED","G1":"PASS","criteria":7,"contract_checks":101,
    "formal_protocol_frozen":False,"all_findings":"OPEN","next":"W1 / G2","manifest_sha256":sha(HERE/"manifest.json")},ensure_ascii=False))
