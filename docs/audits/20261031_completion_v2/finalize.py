"""Register this completion review without promoting any stage; seal evidence."""
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_new(path, value):
    with path.open("x") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write("\n")


def main():
    if (OUT / "manifest.json").exists():
        raise FileExistsError("Audit already sealed")
    at = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()
    plan = ROOT / "docs/plans/20261028_execution"
    registry_path = plan / "acceptance-registry.json"
    registry = json.loads(registry_path.read_text())
    before_state = {"stages": registry["stages"], "scientific_claims": registry["scientific_claims"]}
    expected = json.loads((OUT / "audit-results.json").read_text())
    assert {s["id"]: s["status"] for s in registry["stages"]} == expected["stage_status"]
    assert registry["scientific_claims"] == expected["scientific_claims"]
    artifacts = [{"path": str((OUT / name).relative_to(ROOT)), "sha256": sha(OUT / name)}
                 for name in ("README.md", "audit-results.json", "criterion-review.csv", "reviewed-sources.json")]
    history = registry.setdefault("completion_audits", [])
    audit_id = "20261031_completion_v2"
    assert not any(r["audit_id"] == audit_id for r in history)
    prior_registry_sha = sha(registry_path)
    history.append({"audit_id": audit_id, "assessed_at": at,
                    "reviewed_by": "Codex / single-agent completion audit",
                    "result": "NO_STAGE_PROMOTION",
                    "notes": "G0 PASS保留；G1-G8仍NOT_STARTED；3/49条已验收；C1-C5仍NOT_EVALUATED。329离线测试通过，161源码/21测试文件及17矩阵状态摘要与10月28日一致。",
                    "input_registry_sha256": prior_registry_sha,
                    "artifacts": artifacts})
    registry_path.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n")
    after_registry = json.loads(registry_path.read_text())
    assert before_state == {"stages": after_registry["stages"], "scientific_claims": after_registry["scientific_claims"]}
    protocol_sha = sha(plan / "protocol-freeze.json")
    report_sha = sha(OUT / "README.md")
    results_sha = sha(OUT / "audit-results.json")
    with (plan / "execution-log.md").open("a") as f:
        f.write(f"""
## 2026-10-31 · 当前完成情况复核（不推进阶段）

- 审计ID：{audit_id}；审查时间：{at}；审查者：Codex单代理。依据当前49条标准逐阶段核对，复核既有G0证据；未启动G1实现或后续实验。
- 完成判定：G0仍PASS（3/3），G1—G8仍NOT_STARTED（其余46条无PASS）；C1—C5仍NOT_EVALUATED；method/formal均未冻结。登记复核元数据，不改任何原验收记录、标准、协议或阈值。
- 实测：329离线测试，0failure/error/skip；161业务源码和21测试文件与10月28日SHA-256一致；11份原G0证据哈希一致。17矩阵460槽位仍377 completed、72 dry_run、1 failed、1 started、9 not_started；376摘要来源匹配，作业状态/摘要与10月28日无变化。旧结果不计新偏好主实验完成。
- 反例：跨模型planning缓存、风险流改变长期画像、scene覆盖及旧时钟探针仍复现；新增0偏好反馈合成风险诊断risk_sensitivity 0.2→1.0，时距1.2→约2.2。均为实现诊断，不是新方法科学效果。范围外旧缺陷不自动加为主线门禁。
- 实际命令：`MPLCONFIGDIR=/private/tmp/responsivegpt-completion-20261031 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python -u docs/audits/20261031_completion_v2/audit.py`；`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python docs/audits/20261031_completion_v2/review_completion.py`；门禁默认、`--before G1`预期exit0，`--require G1`、`--before G2`、`--before G7`预期exit2，均符合预期。完整参数/输出见审计commands与verification。
- 失败保留：初次系统python3为3.9.6，在类型注解处中断；v1失败记录及manifest保留。随后用原有Python3.12.4完成复核，未安装依赖，未将失败尝试记为测试通过。
- 身份与证据：Git HEAD仍245c2c8174022ec93c3a68ff7285f10fdea37116，工作树身份以source_snapshot/test-source-hashes/reviewed-sources为准；协议SHA-256 `{protocol_sha}`。报告 `docs/audits/20261031_completion_v2/README.md` SHA-256 `{report_sha}`；机器结果audit-results.json SHA-256 `{results_sha}`；全部原始证据与脚本由该目录manifest.json封存，登记复核见registration-verification.json。
- 本次仅新增本地审计与管理登记；未改业务代码、NAS、旧审计证据，未调用模型、训练、恢复中断请求或跑正式实验。下一项仍是G1七项契约/任务/曝光与调用链冻结，之后按G2→G8推进；不添加人工标注或旧矩阵补跑任务。
""")
    checks = []
    for args, expected_exit in (([], 0), (["--before", "G1"], 0), (["--before", "G2"], 2), (["--before", "G7"], 2)):
        argv = [sys.executable, "scripts/check_route_acceptance.py", *args]
        p = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True)
        checks.append({"argv": argv, "exit_code": p.returncode, "expected_exit_code": expected_exit,
                       "as_expected": p.returncode == expected_exit, "stdout": p.stdout, "stderr": p.stderr})
    assertions = {
        "gate_checks_as_expected": all(x["as_expected"] for x in checks),
        "stage_evidence_and_claims_unchanged": before_state == {"stages": after_registry["stages"], "scientific_claims": after_registry["scientific_claims"]},
        "protocol_unchanged": protocol_sha == json.loads((OUT / "reviewed-sources.json").read_text())["source_sha256"]["docs/plans/20261028_execution/protocol-freeze.json"]["sha256"],
        "criteria_unchanged": sha(plan / "acceptance-criteria.csv") == registry["criteria_sha256"],
        "registered_artifacts_match": all(sha(ROOT / a["path"]) == a["sha256"] for a in artifacts),
        "business_sources_unchanged": all(sha(Path(p)) == s["sha256"] for p, s in json.loads((OUT / "source_snapshot.json").read_text())["modules"].items()),
    }
    write_new(OUT / "registration-verification.json", {"at": at, "assertions": assertions, "gate_checks": checks,
                                                       "registry_after_sha256": sha(registry_path),
                                                       "execution_log_after_sha256": sha(plan / "execution-log.md")})
    assert all(assertions.values()), assertions
    write_new(OUT / "supplemental-commands.json", {
        "semantic_review": {"argv": ["/opt/anaconda3/bin/python", "docs/audits/20261031_completion_v2/review_completion.py"],
                            "environment": {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": "src"}, "exit_code": 0,
                            "stdout": "{\"criteria_reviewed\": 49, \"registered_pass\": 3, \"candidate_named_artifacts_found\": [], \"risk_only_profile_change\": true}"},
        "registration_and_seal": {"argv": [sys.executable, "docs/audits/20261031_completion_v2/finalize.py"],
                                  "input_registry_sha256": prior_registry_sha, "artifacts": artifacts},
        "review_notes": "Report conclusions reflect direct local source/evidence reading; no literature searches or model experiments.",
    })
    files = {str(p.relative_to(OUT)): sha(p) for p in sorted(OUT.rglob("*")) if p.is_file()}
    write_new(OUT / "manifest.json", {"schema_version": 1, "audit_id": audit_id, "sealed_at": at,
                                     "policy": "Immutable audit snapshot; future reruns use a new directory. Manifest excludes only itself.",
                                     "prior_failed_attempt_manifest": {"path": "docs/audits/20261031_completion_v1/manifest.json",
                                                                       "sha256": sha(OUT.parent / "20261031_completion_v1/manifest.json")},
                                     "files": files})
    print(json.dumps({"registered_audit": audit_id, "stage_changes": 0, "checks": assertions,
                      "sealed_files": len(files), "manifest_sha256": sha(OUT / "manifest.json")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
