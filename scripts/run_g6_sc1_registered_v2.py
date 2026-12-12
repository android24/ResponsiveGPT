"""Prepare/check an immutable offline SC1 grid. Authorization and execution are separate commands."""
import argparse
from contextlib import contextmanager
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import socket
import sqlite3
import subprocess
import sys

from scripts import audit_g6_sc1_admission as old
from responsivegpt.application import g6_window_candidate as r4
from responsivegpt.application.execution_runner import source_identity
from responsivegpt.application.g6_sc1_runner_v2 import SC1StudyV2
from responsivegpt.evaluation.g6_sc1_batch import review_grid, verify_slot
from responsivegpt.infrastructure.atomic_io import atomic_json, sync_directory

ROOT = old.ROOT
PLAN = Path("docs/plans/20261205_g6_sc1_dispatch_v2")
RAW = Path("runs/g6_sc1_direction_diagnostic_v2")
MANIFEST = PLAN/"manifest.json"
AUTH = PLAN/"authorization.json"
WIRING = Path("docs/verification/20261205_g6_sc1_v2_wiring")
PROBE = Path("docs/verification/20261205_g6_sc1_dispatch_v2")
WIRING_SHA = "5ce4be9b4746931fa47c016aa1fcb16b64f54c321c33377935eee9365cb500ad"
SCRIPT = Path("scripts/run_g6_sc1_registered_v2.py")
require = old.require


def fresh(path):
    require(path.resolve()==path and not path.exists() and not path.is_symlink(),
            f"Occupied or indirect path; no resume/replacement: {path}")


def exclusive_json(path, record):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(record, stream, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    sync_directory(path.parent)


def route():
    cmd = [sys.executable,"-B","scripts/check_route_acceptance.py","--before","G6"]
    report = json.loads(subprocess.check_output(cmd,cwd=ROOT))
    require(report["validation_status"]=="PASS" and report["registry_integrity"]=="PASS" and
            report["stage_status"]["G6"]=="IN_PROGRESS" and report["stage_status"]["G7"]=="NOT_STARTED"
            and not report["formal_protocol_frozen"],"not admitted to G6 development")
    return report


def verify_inventory(path):
    for line in path.read_text().splitlines():
        digest, name = line.split(None,1)
        old.check_member(ROOT,name,digest)


def make_manifest():
    require(Path.cwd()==ROOT and (ROOT/PLAN).resolve()==ROOT/PLAN, "use the declared worktree root")
    require(os.environ.get("OPENBLAS_NUM_THREADS")=="1" and sys.dont_write_bytecode,
            "use the sealed single-thread, -B command")
    gate = route()
    old.check_member(ROOT,WIRING/"SHA256SUMS",WIRING_SHA)
    verify_inventory(ROOT/WIRING/"SHA256SUMS")
    verify_inventory(ROOT/WIRING/"raw-SHA256SUMS")
    previous = old.read(ROOT/WIRING/"exposure-recheck.json")
    archive = Path(previous["archive_root"])
    audit = old.audit(archive)
    require(audit["exposure_check_pass"] and not audit["workspace_root_occupied"], "overlap or prior batch occupied")
    require(audit["source_tree_identity"]==previous["source_tree_identity"] and
            audit["public_configurations"]==previous["public_configurations"], "previously reviewed method changed")
    fresh(ROOT/RAW)
    fresh(archive/RAW)
    probe = json.loads(subprocess.check_output([sys.executable,"-B",str(PROBE/"probe.py"),"check"],cwd=ROOT))
    require(probe==old.read(ROOT/PROBE/"probe-review.json") and probe["registered_jobs"]==0 and
            probe["real_studies"]==1 and probe["source_frames"]==900 and probe["untouched_after_stop"]==10,
            "closed nonregistered handoff evidence did not reproduce")
    private = old.read(ROOT/old.PLAN/"evaluator-cells.json")
    slots = []
    for cell in private["cells"]:
        cfg = audit["public_configurations"][cell["context"]]
        target = dict(zip(private["target_order"],cell["target"],strict=True))
        for name in cell["slots"]:
            row = audit["slots"][len(slots)]
            require(row["slot"]==name and row["public_config_sha256"]==old.identity(cfg)
                    and row["evaluator_target_fingerprint"]==old.target_fingerprint(target),"preregistration mismatch")
            slots.append(dict(slot=name, workspace=str(RAW/Path(row["workspace"]).name),
                              coordinate=row["coordinate"], expected_sign=cell["expected_p1_sign"], arm=row["arm"],
                              public_config=cfg,evaluator_target=target))
    require(len(slots)==len({r["workspace"] for r in slots})==12 and
            [(r["coordinate"],r["expected_sign"],r["arm"]) for r in slots]==
            [(d,s,a) for d in ("following_margin_s","progress_speed_mps") for s in (-1,1) for a in "ABC"],
            "not the exact ordered preregistered grid")
    cmd = ["env","PYTHONPATH=src:.","OPENBLAS_NUM_THREADS=1",sys.executable,"-B",str(SCRIPT)]
    helpers = [SCRIPT,PROBE/"probe.py",PROBE/"probe-review.json",PROBE/"tests.txt",Path("tests/test_g6_sc1_dispatch_v2.py"),
               Path("scripts/audit_g6_sc1_admission.py"),Path("scripts/prepare_g6_holdout.py"),
               Path("scripts/check_route_acceptance.py"),old.PLAN/"protocol.json",old.PLAN/"evaluator-cells.json",
               Path("docs/plans/20261028_execution/protocol-freeze.json"),Path("docs/plans/20261028_execution/acceptance-criteria.csv")]
    return dict(schema="sc1_ordered_offline_v2",scope="12 registered finite G6 development slots, no cloud or formal holdout",
                slots=slots, batch_root=str(RAW), raw_review=str(RAW/"batch.json"), caps=audit["run_caps"],
                total_caps=audit["aggregate_caps"], max_concurrent_slots=1, retries=0,
                stop_policy="engineering failure or interruption: preserve evidence, no resume; scientific counterexample/unknown: retain and continue",
                source_tree_sha256=audit["source_tree_identity"], scripts_and_contracts={str(p):old.sha(ROOT/p) for p in helpers},
                wiring_inventory_sha256=WIRING_SHA,r4=audit["r4"],cw1_sha256=audit["cw1_sha256"],
                exposure=audit["exposure"],archive_root=str(archive), workspace_root=str(ROOT),route_gate=gate,
                environment=dict(python=sys.executable,python_version=platform.python_version(),system=platform.system(),
                                 machine=platform.machine(),sqlite=sqlite3.sqlite_version,
                                 packages={k:version(k) for k in ("openai","httpx","numpy","requests","pydantic")}),
                release_file=str(AUTH),release_required=True,
                launch_argv=cmd+["run","--sha256","<SHA256 of manifest.json>"],
                review_argv=cmd[:-1]+["scripts/review_g6_sc1_batch.py","--manifest",str(MANIFEST),"--sha256",
                                      "<SHA256 of manifest.json>","--new-report",str(PLAN/"postrun-review")])


def checked_manifest(digest):
    path = old.member(ROOT,MANIFEST)
    old.check_member(ROOT,MANIFEST,digest)
    sealed = old.read(path)
    # Reject edits even if the caller supplies the digest of the edited file.
    require(sealed==make_manifest(),"live scope, source, environment, exposure or plan changed; stop")
    return sealed


def approval(plan, digest, statement):
    require(isinstance(statement,str) and statement.strip(), "explicit user approval text required")
    return dict(status="AUTHORIZED_SINGLE_USE_OFFLINE",manifest_sha256=digest,scope=plan["scope"],
                limits=plan["total_caps"],statement=statement)


@contextmanager
def offline():
    def deny(*args, **kwargs):
        raise PermissionError("SC1 permits local contract transport only")
    previous=(socket.create_connection,socket.socket.connect,socket.socket.connect_ex)
    socket.create_connection=socket.socket.connect=socket.socket.connect_ex=deny
    try:
        yield
    finally:
        socket.create_connection,socket.socket.connect,socket.socket.connect_ex=previous


def run_and_review(path, entry, source_sha):
    fresh(path)
    cfg, target = entry["public_config"], entry["evaluator_target"]
    uid, = cfg["users"]
    require(cfg["inference_mode"]=="offline_contract" and cfg["fixture_bias"]==0 and "cloud_binding" not in cfg,
            "offline public configuration required")
    require(old.identity(source_identity())==source_sha, "source changed between slots")
    with offline():
        study = SC1StudyV2(path,cfg,{uid:target},compensation_arm=entry["arm"],coordinate=entry["coordinate"],
                           evaluation_initial=cfg["initial"],resume=False)
        try:
            study.run()
            r4.save_receipts(study)
            atomic_json(path/"cw1.json",dict(request=study.confirmation.request,answer=study.confirmation.answer))
        finally:
            study.close()
    owner = old.read(path/"run_identity.json")
    require(old.identity(owner["identity"]["source"])==source_sha,"owned source differs from admission")
    result = verify_slot(path,config=cfg,target=target,coordinate=entry["coordinate"],arm=entry["arm"])
    files = sorted(p for p in path.rglob("*") if p.is_file())
    require(all(p.resolve()==p for p in files), "indirect raw evidence")
    inventory={str(p.relative_to(path)):old.sha(p) for p in files}
    exclusive_json(path/"raw-sha256.json",inventory)
    return dict(result,raw_inventory_sha256=old.sha(path/"raw-sha256.json"))


def sequence(plan, digest, release, root):
    slots = plan["slots"]
    keys = [(r["coordinate"],r["expected_sign"],r["arm"]) for r in slots]
    entries = dict(zip(keys,slots))
    paths = {k:ROOT/r["workspace"] for k,r in entries.items()}
    require(root==ROOT/plan["batch_root"] and root.resolve()==root and len(set(paths.values()))==12 and
            all(p.parent==root and p.resolve()==p for p in paths.values()),"unexpected slot paths")
    require(release==approval(plan,digest,release.get("statement")), "release does not bind this manifest and budget")
    # mkdir is the single-use claim even if interrupted before the first receipt.
    fresh(root)
    root.mkdir(exist_ok=False)
    sync_directory(root.parent)
    exclusive_json(root/"start.json",dict(manifest_sha256=digest,release=release))
    latest = None
    def persist(state):
        nonlocal latest
        latest=state
        atomic_json(root/"batch.json",dict(manifest_sha256=digest,**state))
    try:
        return review_grid(keys,lambda k:run_and_review(paths[k],entries[k],plan["source_tree_sha256"]),persist)
    except (KeyboardInterrupt,SystemExit) as exc:
        if latest is not None:
            for slot in latest["slots"]:
                if slot["status"]=="STARTED":
                    slot["status"]="INTERRUPTED"
            latest.update(status="INTERRUPTED",error=type(exc).__name__)
            persist(latest)
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_subparsers(dest="mode",required=True)
    modes.add_parser("prepare")
    for mode in ("check","authorize","run"):
        sub=modes.add_parser(mode)
        sub.add_argument("--sha256",required=True)
        if mode=="authorize":
            sub.add_argument("--user-statement",required=True)
    args=parser.parse_args()
    if args.mode=="prepare":
        plan=make_manifest()
        (ROOT/PLAN).mkdir(exist_ok=True)
        path=ROOT/MANIFEST
        fresh(path)
        exclusive_json(path,plan)
        path.chmod(0o444)
        print("PREPARED_NOT_AUTHORIZED",old.sha(path))
        return
    plan=checked_manifest(args.sha256)
    if args.mode=="check":
        status = "NOT_AUTHORIZED"
        if (ROOT/AUTH).exists() or (ROOT/AUTH).is_symlink():
            release=old.read(old.member(ROOT,AUTH))
            require(release==approval(plan,args.sha256,release.get("statement")),"release mismatch")
            status = "AUTHORIZED_NOT_STARTED"
        print("ADMISSION_PASS",status,"slots:",len(plan["slots"]),"sha256:",args.sha256)
    elif args.mode=="authorize":
        fresh(ROOT/AUTH)
        exclusive_json(ROOT/AUTH,approval(plan,args.sha256,args.user_statement))
        (ROOT/AUTH).chmod(0o444)
        print("AUTHORIZED_NOT_STARTED")
    else:
        release=old.read(old.member(ROOT,AUTH))
        print(sequence(plan,args.sha256,release,ROOT/RAW)["status"])


if __name__=="__main__":
    main()
