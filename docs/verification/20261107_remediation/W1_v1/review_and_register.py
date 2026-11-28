"""Record a bounded W1 review; refuse overwriting an accepted review."""
import ast
from datetime import datetime
import difflib
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
REL = str(HERE.relative_to(ROOT))
NOW = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def artifact(name):
    p = HERE / name
    return {"path": str(p.relative_to(ROOT)), "sha256": sha(p)}


if (HERE / "content-review.json").exists() or (HERE / "manifest.json").exists():
    raise RuntimeError("Review already recorded; use a new evidence version")

before = json.loads((HERE / "before.json").read_text())
final = json.loads((HERE / "final/result.json").read_text())
assert final["success"] and final["run"] == 353
assert all(final[k] == 0 for k in ("failures", "errors", "skipped", "blocked_socket_attempts", "real_network_calls"))
for p, h in final["source_sha256"].items():
    assert sha(ROOT / p) == h, ("source changed after tests", p)

immutable = {}
for path, digest in before["immutable_manifests"].items():
    p = ROOT / path
    assert sha(p) == digest
    manifest = json.loads(p.read_text())
    for child, want in manifest["files"].items():
        assert sha(p.parent / child) == want, (path, child)
    immutable[path] = {"sha256": digest, "files_verified": len(manifest["files"])}

code_before = {p: h for p, h in before["files"].items() if p.startswith(("src/", "tests/", "scripts/"))}
code_after = final["source_sha256"]
changed = sorted(p for p, h in code_before.items() if sha(ROOT / p) != h)
added = sorted(set(code_after) - set(code_before))
assert all((ROOT / p).is_file() for p in code_before)
patches = []
for p in [*changed, *added]:
    old = (HERE / "before" / p).read_text() if p in code_before else ""
    patches.extend(difflib.unified_diff(old.splitlines(True), (ROOT / p).read_text().splitlines(True), fromfile="W1-before/" + p, tofile="W1-after/" + p))
(HERE / "source-delta.patch").write_text("".join(patches))
inventory = {"comparison_base": "W1 before snapshot, not Git HEAD (pre-existing worktree edits preserved)",
             "modified": changed, "added": added, "deleted": [],
             "before_sha256": code_before, "after_sha256": code_after}
save("source-identity.json", inventory)


def tests(text):
    tree = ast.parse(text)
    return sorted(f"{cls.name}.{method.name}" for cls in tree.body if isinstance(cls, ast.ClassDef)
                  for method in cls.body if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) and method.name.startswith("test_"))


retention = {}
for p in code_before:
    if p.startswith("tests/"):
        old = tests((HERE / "before" / p).read_text())
        new = tests((ROOT / p).read_text())
        assert set(old) <= set(new), p
        retention[p] = {"before_tests": len(old), "after_tests": len(new), "removed": []}
assert sum(v["before_tests"] for v in retention.values()) == 329
save("test-retention.json", retention)

raw = {}
for label, expected in (("cli_zero_shard", [0, 2]), ("cli_adaptation", [0, 2, 4, 6])):
    fixture = HERE / "final/fixtures" / label
    selection = json.loads((fixture / "selection_manifest.json").read_text())
    source = HERE / "final/fixtures" / (label + "_inputs") / "summary.csv"
    assert sha(source) == selection["source_sha256"]
    assert selection["selected_ids"] == expected
    assert selection["planned_execution_ids"] == selection["executed_ids"] == [0]
    events = [json.loads(line)["event_index"] for line in (fixture / "episode_summary.jsonl").read_text().splitlines()]
    assert events == [0]
    if label == "cli_adaptation":
        census = source.parent / "highd_cumulative_census.csv"
        assert list(selection["adaptation_context"]["census_hashes"].values()) == [sha(census)]
        assert selection["adaptation_pool_ids"] == [0, 2] and selection["adaptation_ids"] == [0]
    raw[label] = {"source_sha256": sha(source), "selected_ids": expected, "planned_ids": [0], "episode_ids": events,
                  "selection_artifact": artifact("final/fixtures/" + label + "/selection_manifest.json")}
builder = HERE / "final/fixtures/builder_identity"
assert not (builder / "episode_checkpoint.json").exists()  # Preserved missing-first-commit injection.
marker = json.loads((builder / "run_identity.json").read_text())
config = json.loads((builder / "config.json").read_text())
assert marker["run_id"] == config["run_id"]
raw["builder_identity"] = {"run_id": marker["run_id"], "configuration_preserved": True,
                           "missing_checkpoint_preserved": True, "scope": "rule_only inspect fixture; rejection/byte invariants asserted by actual builder test"}
save("raw-output-review.json", raw)

commands = []
for label in ("red", "green1", "full1", "full2", "full3", "full4", "full5", "final"):
    result = json.loads((HERE / label / "result.json").read_text())
    commands.append({"batch": label, "command": ["/opt/anaconda3/bin/python", *result["command"]],
                     "cwd": str(ROOT), "env": {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": "src"},
                     "exit_code": 0 if result["success"] else 1,
                     "observed": {k: result[k] for k in ("run", "failures", "errors", "skipped", "blocked_socket_attempts", "real_network_calls")},
                     "raw_log": artifact(label + "/tests.log"), "result": artifact(label + "/result.json")})
save("commands.json", commands)

review = {
    "work_package": "W1", "result": "VERIFIED", "assessed_at": NOW,
    "reviewed_by": "Codex / single-agent source and raw-evidence review; not an independent human review",
    "scope": "Selection, call/cache identity and exclusive local run ownership; no new method experiment",
    "F01": {"result": "VERIFIED", "original_probe": "shard_zero",
            "conclusion": "零号分片在真实CLI/runner、fingerprint和validator均保留；独立集合校验拒绝重复/遗漏/越界、错误执行子集、适配池与limit顺序错误；输入/适配census改变先拒绝恢复且文件字节不变。",
            "reviewed_boundaries": ["None/legacy -1 sentinel/end=0", "boolean/fraction/negative/range errors", "partition coverage for empty and nonempty universes", "source/seed/range/shard/limit identity", "adaptation pool before limit", "actual validator rejects corrupted IDs"]},
    "F08": {"result": "IN_PROGRESS", "original_probe": "planning_cache_cross_model",
            "W1_conclusion": "外层planning及JSON/messages缓存包括模型/路由/生成设置身份；A→B隔离、同身份命中。RAG包含完整画像和KB/embedding身份，向量缓存包含endpoint/normalization；旧namespace保留。无可证明身份的自定义客户端仅绕过其持久缓存。",
            "remaining": "W5的实际PreferenceSnapshot贯通、用户记忆隔离及错用户/旧版本/过期提案拒用尚未实现，不能最终关闭F08或验收REL-01。"},
    "F15": {"result": "IN_PROGRESS", "original_probe": "run_directory_collision",
            "W1_conclusion": "UUID目录及排他marker、create/resume语义、身份先验和单写者锁已接实际builder；同秒/tag与4进程独立、错身份拒绝且config不变。稳定matrix空目录仅允许外层.job.lock。",
            "remaining": "W2请求账本归属、无checkpoint对账、完整崩溃恢复尚未完成；当前无checkpoint明确拒绝并保留原文件。不能最终关闭F15或验收REL-07。"},
    "compatibility": ["replay method identity is responsivegpt_replay_w1_v31; this is not the unimplemented frozen new preference method",
                      "old run directories without identity cannot silently resume; retain for W2 migration/reconciliation",
                      "legacy results/caches remain unchanged; new cache namespaces are distinct",
                      "three existing test files changed only logger-fixture ownership order or v3 namespace expectation; no baseline test removed/skipped",
                      "_prepare_resume_run_dir historical destructive helper is still unresolved F07/W2; no checkpoint branch now unreachable from authenticated builder resume, but direct helper remains unchanged"],
    "failed_attempts_retained": {"red": "15 cases before fixes: 6 failures,9 errors", "full1": "344 cases: 1 failure,19 errors; fixture ownership/namespace migration and early builder protocol preflight corrected; full logs retained"},
    "network_scope": "Sockets blocked before Python test discovery; provider/embedding paths mocked. Four child processes only exercise RunLogger local paths; not an OS-wide network sandbox claim.",
    "immutable_inputs": immutable,
    "stage_effect": "G0/G1 PASS unchanged; G2 IN_PROGRESS without PASS criteria; G3-G8 NOT_STARTED; C1-C5 NOT_EVALUATED; formal protocol unchanged/unfrozen",
    "limitations": ["local POSIX single-writer lock only; NAS/distributed semantics untested and not claimed", "request accounting, streaming/resource stress and transaction recovery belong to W2/W7", "no scientific efficacy, model language pilot or full env.step evidence"]
}
save("content-review.json", review)

(HERE / "README.md").write_text("""# W1 身份与选择可靠性修复验收

W1已完成；F01 VERIFIED，F08/F15仅W1部分通过，最终关闭仍分别在W5/W2。G2保持IN_PROGRESS，未新增任何阶段PASS或科学SUPPORTED。

本轮统一range/shard/seed/limit解析与选择清单，修复shard_id=0和end_index=0；独立验证全集、执行子集、适配池与limit顺序。实际CLI/runner、指纹、validator及builder恢复身份均已接入。新增排他运行身份、UUID目录和单执行者锁；恢复先核对source/config/data/profile/KB/model身份，缺checkpoint保留证据并拒绝自动恢复。

规划外层、JSON/messages和RAG/向量缓存分别使用完整语义身份；更换模型、endpoint、生成设置、私有上下文、画像/KB/embedding内容身份后不会误命中，完全相同身份仍能复用。新namespace隔离旧缓存。新偏好快照贯通与记忆隔离仍待W5，当前不得将F08/REL-01最终验收。

最终离线回归353项：原329项保留、24项新增，0failure/error/skip，0真实网络调用。主进程在导入测试前阻断Python socket，provider/embedding为替身，子进程只执行本地目录创建。真实builder夹具采用rule_only/inspect，不能作科学效果或执行闭环证据。

原始命令与各轮退出码见commands.json，完整日志/最终代码身份见final/result.json及final/tests.log；原始反例和中间失败均保留。内容审查见content-review.json，实际选择输出及输入哈希核对见raw-output-review.json；源码差异以本轮before为基线，见source-delta.patch和source-identity.json，不将既有工作树修改归入W1。

兼容变更：重放代码版本responsivegpt_replay_w1_v31，不冒充冻结的新方法。旧无身份目录不能隐式恢复，留给W2显式迁移/对账；旧结果和已封存审计/计划/W0合同逐项哈希不变。三份既有测试仅调整logger取得目录所有权的时机及缓存v3断言，未删除或跳过测试。

下一项W2：原子存储、持久请求账本、未知usage/reservation、严格响应、序列化及恢复故障矩阵；特别是无首checkpoint时保留和对账。旧_prepare_resume_run_dir helper本身仍待F07/W2修复，当前不宣称完整恢复可靠。W2修改本轮已验证源码时必须失效并重新验证受影响的F01证据。

本批最终由manifest.json封存；之后新审查/变更使用新目录。本批未读取NAS/私密配置、未运行真实模型、训练、历史重算或矩阵。
""")

registry_path = ROOT / "docs/plans/20261028_execution/acceptance-registry.json"
registry = json.loads(registry_path.read_text())
old_registry = json.loads((HERE / "before/docs/plans/20261028_execution/acceptance-registry.json").read_text())
assert registry["stages"][:2] == old_registry["stages"][:2]
assert registry["scientific_claims"] == old_registry["scientific_claims"]
for name in ("acceptance-criteria.csv", "protocol-freeze.json"):
    assert sha(ROOT / "docs/plans/20261028_execution" / name) == before["files"]["docs/plans/20261028_execution/" + name]
program = registry["remediation_programs"][-1]
program["finding_statuses"]["F01"] = "VERIFIED"
program["verified_finding_count"] = 1
program["notes"] = "W0合同与W1已完成；F01 VERIFIED；F08/F15仅完成W1部分，后续仍mandatory；其余14项F及六项A未验收。原49条标准和科学状态不变。"
artifacts = [artifact(n) for n in ("README.md", "content-review.json", "commands.json", "source-identity.json", "source-delta.patch", "raw-output-review.json", "test-retention.json", "final/result.json", "final/tests.log")]
program["work_packages"]["W1"].update(status="VERIFIED", started_at=before["started_at"], completed_at=NOW,
    notes="353离线测试通过；入口级选择/缓存身份/并发目录及拒绝路径内容复核。W1局部完成不提升G2。", artifacts=artifacts)
f01_code = [p for p in code_after if p in ("src/responsivegpt/experiments/selection_manifest.py", "src/responsivegpt/experiments/experiment_fingerprint.py", "src/responsivegpt/experiments/experiment_matrix.py", "src/responsivegpt/experiments/job_spec.py", "src/responsivegpt/experiments/validate_runs.py", "src/responsivegpt/interface/runner_core.py", "src/responsivegpt/interface/experiment_builder.py", "src/responsivegpt/interface/run_ablation.py", "tests/test_remediation_selection_identity.py", "scripts/run_remediation_checks.py", "scripts/check_remediation_completion.py")]
program["evidence_records"].append({"issue_id":"F01", "result":"VERIFIED", "assessed_at":NOW,
    "reviewed_by":review["reviewed_by"], "notes":review["F01"]["conclusion"], "artifacts":artifacts,
    "commands":[{"command":commands[-1]["command"],"env":commands[-1]["env"],"exit_code":0}],
    "code_sha256":{p:code_after[p] for p in f01_code}})
program.setdefault("partial_evidence_records", []).extend([
    {"issue_id":key,"work_package":"W1","result":"PARTIAL_VERIFIED","assessed_at":NOW,
     "notes":review[key]["W1_conclusion"],"remaining":review[key]["remaining"],"artifacts":artifacts}
    for key in ("F08","F15")])
registry["updated_date"] = "2026-11-07"
registry_path.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+"\n")

# Save newly touched status-document baselines separately from initial snapshot.
extra = {}
for rel in ("README.md", "src/responsivegpt/experiments/README.md"):
    p = ROOT / rel
    dst = HERE / "before" / rel
    dst.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(p,dst)
    extra[rel] = sha(dst)
save("additional-status-before.json", {"captured_at":NOW,"files":extra})
p = ROOT / "README.md"
text = p.read_text().replace("All 17 audited implementation\nissues remain OPEN. Business code is unchanged by W0.",
    "W1 reliability repairs are complete: F01 is VERIFIED, while F08/F15\nremain IN_PROGRESS for W5/W2 closure. G2 is IN_PROGRESS; the other 14 findings\nand all six architecture controls remain OPEN. Final W1 offline regression:\n353 tests, zero failures/errors/skips.")
text = text.replace("The [W0 contract bundle]", "The [W1 evidence](docs/verification/20261107_remediation/W1_v1/README.md) records\nselection, cache identity and exclusive run ownership repairs. W2 request\naccounting, storage and recovery is next.\n\nThe [W0 contract bundle]")
p.write_text(text)
p = ROOT / "src/responsivegpt/experiments/README.md"
text = p.read_text().replace("As reviewed on 2026-11-02, only G0 is PASS; G1-G8 are not accepted and the method\nand formal protocol remain unfrozen. Begin with the task/method contract in G1.",
    "As of 2026-11-07, G0 and G1/W0 contracts are PASS. W1 is verified and G2\nis IN_PROGRESS; W2 storage/request/recovery is next. G2-G8 are not accepted.\nMethod design is frozen; the formal protocol remains unfrozen. The repaired\nlegacy replay identity is responsivegpt_replay_w1_v31 and does not implement\nthe frozen new preference method.").replace("--before G1", "--before G2")
p.write_text(text)
p = ROOT / "docs/plans/20261028_execution/README.md"
text = p.read_text().replace("W0契约已完成，17项业务修复尚未开始。", "W0契约和W1已完成；F01已验收，F08/F15仅W1部分通过。当前G2进行中，后续W2。")
text = text.replace("该授权未启动W1业务修复或付费运行。", "后续用户已授权并完成W1业务修复；没有授权或启动付费运行。")
text = text.replace("G0与G1 PASS；G2—G8 NOT_STARTED。W0方法与接口契约已冻结，实际实现未完成；正式实验协议、样本/模型预算仍未冻结。下一项G2/W1身份与选择可靠性修复。", "G0与G1 PASS；G2 IN_PROGRESS，G3—G8 NOT_STARTED。W0方法与接口契约已冻结，实际新方法未完成；正式实验协议、样本/模型预算仍未冻结。W1已完成353项离线回归与内容复核，F01 VERIFIED；F08/F15等待W5/W2最终关闭。下一项G2/W2存储、请求账本与恢复。")
text += "\n2026-11-07 W1交付：[验收与迁移说明](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/"+REL+"/README.md>)。专项已关闭1/17项、架构控制0/6；不代表G2已通过。\n"
p.write_text(text)
p = ROOT / "docs/plans/20261028_execution/execution-log.md"
with p.open("a") as out:
    out.write("\n## 2026-11-07 · W1身份与选择可靠性修复\n\n"
              "- 用户授权继续下一工作包；开始前默认与before G2通过，before G3预期拒绝。W1 VERIFIED；F01 VERIFIED，F08/F15 IN_PROGRESS；其余14项F与六项A仍OPEN。G2 IN_PROGRESS，无G2标准提前PASS，G0/G1原证据和C1—C5不变。\n"
              "- 修复零号分片/end=0、严格参数解析、选择全集与适配池/limit执行子集独立验证；source/census改变先拒绝恢复。规划外层/JSON/messages/RAG/embedding缓存增加模型/endpoint/设置/内容身份且保留合法命中；新namespace不删除旧缓存。UUID目录、create/resume、排他marker和单写者锁接入builder。\n"
              "- 最终命令：PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python scripts/run_remediation_checks.py --all --block-network --output-dir "+REL+"/final；353项（329保留+24新增）0failure/error/skip、0真实网络。实际CLI/runner、真实builder恢复与拒绝、4进程独立创建、缓存替身均通过；原始选择输入/输出与source/config身份封存。无付费模型、NAS、训练或矩阵。\n"
              "- 修改13份既有业务文件、新增3份业务模块、2个回归模块和2个校验脚本；3份既有测试仅目录所有权夹具时机/缓存v3断言迁移，未删/跳过。原15项红测6fail/9error及首次全量1fail/19error完整保留，修正原因见content-review.json。差异相对W1 before而非Git HEAD。\n"
              "- replay代码升版responsivegpt_replay_w1_v31，非新偏好方法实现；49条标准、protocol-freeze及已封存审计/计划/W0逐字节不变。旧无身份run禁止隐式恢复，当前无checkpoint保留并拒绝；_prepare_resume_run_dir完整恢复及ledger归属留W2，快慢RAG同快照/记忆隔离留W5。不能最终关闭F08/F15。\n"
              "- 证据："+REL+"/README.md、content-review.json、commands.json、source-identity.json、raw-output-review.json及manifest.json；单代理内容复核不称独立人工评审。下一项W2；后续源码变化需失效并重验受影响F01证据。\n")

checks = []
specs = [("route", [], 0), ("route", ["--before","G2"], 0), ("route", ["--before","G3"], 2),
         ("route", ["--require","G2"], 2), ("remediation", [], 0), ("remediation", ["--issues","F01"], 0),
         ("remediation", ["--require-all"], 2)]
for family, args, want in specs:
    cmd = ["python3", "scripts/check_route_acceptance.py" if family == "route" else "scripts/check_remediation_completion.py", *args]
    result = subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True)
    checks.append({"command":cmd,"exit_code":result.returncode,"expected_exit_code":want,"stdout":result.stdout,"stderr":result.stderr})
    assert result.returncode == want, checks[-1]
save("gates-after.json", checks)
status = json.loads(checks[0]["stdout"])
(ROOT / "docs/plans/20261028_execution/current-status.json").write_text(json.dumps(status,ensure_ascii=False,indent=2)+"\n")
save("registration-verification.json", {"reviewed_at":NOW,"result":"PASS", "gates_verified":len(checks),
    "G0_G1_records_unchanged":True, "criteria_and_protocol_unchanged":True,
    "immutable_inputs":immutable,"verified_findings":1,"verified_architecture_controls":0,
    "stage_status":status["stage_status"],"scientific_claims":status["scientific_claims"],
    "registration_hashes":{str(p.relative_to(ROOT)):sha(p) for p in [registry_path,ROOT / "docs/plans/20261028_execution/README.md",ROOT / "docs/plans/20261028_execution/execution-log.md",ROOT / "docs/plans/20261028_execution/current-status.json",ROOT / "README.md",ROOT / "src/responsivegpt/experiments/README.md"]}})
print("W1 reviewed and registered; 353 offline tests; F01 verified; F08/F15 partial; G2 in progress")
