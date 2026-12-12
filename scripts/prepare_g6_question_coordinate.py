"""Freeze/check the question-coordinate design. No simulator, requests or dispatch."""
import argparse
import hashlib
import inspect
import json
from pathlib import Path
import platform
import sqlite3
import subprocess
import sys
from importlib.metadata import version

from scripts import prepare_g6_commit_permission as parent
from scripts import g6_question_coordinate_fixture as fixture

audit, ROOT = parent.audit, parent.ROOT
PLAN = Path("docs/plans/20261205_g6_question_coordinate_manifest_v1")
FROZEN = ROOT / PLAN / "frozen"
BATCH = Path("runs/g6_question_coordinate_dev_v1")
DESIGN = fixture.PLAN.relative_to(ROOT)
ENGINEERING = Path("docs/verification/20261205_g6_question_coordinate_fixture_v1")
SEED = "ResponsiveGPT|G6|question-coordinate|v1"
ORDER = (("s01","c01","native"), ("s02","c01","speed"), ("s03","c02","speed"), ("s04","c02","native"))
PINS = {
    DESIGN/"SHA256SUMS":"5c81745b7f13056ed42658c8e60a3a3344cc9410dedc4dd173c2da86a7fdfafa",
    ENGINEERING/"SHA256SUMS":"aeb395b17a67fe595633719564b2256c3921bdb54c11415189f06b9db05d04f9",
    parent.PLAN/"frozen/manifest.json":"965711ed83796be998c2891a8b14faa72a6fcacd821a3b988167f5e1569f6b31",
    Path("docs/verification/20261205_g6_commit_permission_registered_v1/result.json"):
        "4192eb48a6da38f4c1b874b120cfb01c928294f2c696fed5043105a33b4adfa2",
}
require = audit.require


def verify_parents():
    for path, expected in PINS.items():
        audit.check_member(ROOT, path, expected)
        if path.name == "SHA256SUMS":
            for line in (ROOT/path).read_text().splitlines():
                h, name = line.split(None, 1)
                audit.check_member(ROOT,name,h)
    prev = audit.read(parent.FROZEN/"manifest.json")
    for name,h in prev["input_file_sha256"].items():
        audit.check_member(parent.FROZEN,name,h)
    for name,h in prev["source_sha256"].items():
        audit.check_member(ROOT,name,h)
    return prev


def known_inputs(public, targets):
    cfg, initial = public["config"], public["evaluation_initial"]
    return ({parent.target_fingerprint(goal) for cell in targets.values() for goal in cell.values()},
            {parent.environment_fingerprint(p,i) for p,i in zip(cfg["programs"],
             (cfg["initial"], cfg["initial"], initial),strict=True)})


def exposure(prev):
    archive = Path(audit.read(ROOT/parent.PRIOR)["archive_root"])
    for root in (ROOT,archive):
        parent.check_empty_batch(root,BATCH)
    ht,hc,rt,rc,sources = audit.history(archive)
    old = audit.read(parent.FROZEN/"exposure.json")
    require(set(old["historical_targets"]) <= ht and set(old["historical_contexts"]) <= hc and
            set(old["reserved_targets"]) == rt and set(old["reserved_contexts"]) == rc, "history/pool regression")
    pt,pc = known_inputs(audit.read(parent.FROZEN/"public-input.json"),audit.read(parent.FROZEN/"evaluator-inputs.json")["cells"])
    require(pt == {s["evaluator_target_fingerprint"] for s in prev["slots"]} and pc == set(prev["phase_contexts"].values()),
            "consumed manifest fingerprints disagree")
    for name,h in fixture.PINS.items():
        audit.check_member(fixture.BASE,name,h)
    ft,fc = known_inputs(dict(config=audit.read(fixture.BASE/"config.json"),
                         evaluation_initial=audit.read(fixture.BASE/"study.json")["evaluation_initial"]),
                         {"fixture":audit.read(fixture.BASE/"evaluation/targets.json")["targets"]})
    # Merely discovering files is not proof the index actually includes their evaluated contexts.
    require(pt | ft <= ht and pc | fc <= hc, "missing consumed four-slot or engineering exposure")
    require(not (ht & rt or hc & rc) and (len(rt),len(rc)) == (256,768), "reserved pool contamination")
    return dict(historical_targets=sorted(ht), historical_contexts=sorted(hc), reserved_targets=sorted(rt),
                reserved_contexts=sorted(rc), provenance=sources, archive_root=str(archive),
                consumed_four=dict(targets=sorted(pt),contexts=sorted(pc)),
                engineering_fixture=dict(targets=sorted(ft),contexts=sorted(fc)))


def make_files(snapshot):
    protocol = audit.read(ROOT/parent.PLAN/"protocol.json")
    rules = {**protocol["selection"], "seed":SEED}
    bounds = audit.read(ROOT/audit.POOL/"pool.json")["initial_prior_bounds"]
    caps = protocol["budget"]
    ht,hc,rt,rc = (set(snapshot[k]) for k in ("historical_targets","historical_contexts","reserved_targets","reserved_contexts"))
    chosen = parent.select(rules,bounds,ht|rt,hc|rc)
    cfg = parent.execution_config(users=[parent.USER], initial=chosen["adaptation"], programs=list(parent.PROGRAMS),
                initial_preferences={parent.USER:chosen["profile"]}, fixture_bias=0.,
                max_frames=caps["adaptation_frames_per_slot"]+caps["frozen_frames_per_slot"],
                run_limits=dict(max_attempts=caps["local_attempts_per_slot"],max_tokens=caps["synthetic_tokens_per_slot"],
                                stop_on_unresolved=True))
    public = dict(config=cfg,evaluation_initial=chosen["evaluation"])
    cells = {k:{parent.USER:v} for k,v in chosen["goals"].items()}
    slots = []
    for slot,cell,arm in ORDER:
        workspace = BATCH/slot
        parent.ControlledEvaluator(cells[cell])  # Validate bounds only; no feedback or score.
        inspect.signature(fixture.QuestionStudy).bind(ROOT/workspace,cfg,cells[cell],question_arm=arm,
                                                      evaluation_initial=public["evaluation_initial"])
        slots.append(dict(slot=slot,workspace=str(workspace),evaluator_cell=cell,question_arm=arm,
                          public_input_hash=audit.identity(public),target_fingerprint=chosen["target_fingerprints"][cell],
                          status_at_freeze="NOT_STARTED"))
    overlaps = {k:audit.overlap_fields(v,chosen["context_fingerprints"],ht,hc,rt,rc)
                for k,v in chosen["target_fingerprints"].items()}
    require(all(not any(row.values()) for row in overlaps.values()), "selected pair overlaps")
    files = {"public-input.json":public, "evaluator-inputs.json":dict(cells=cells,scope="evaluator only"),
             "exposure.json":dict(snapshot=snapshot, initial_envelope=bounds,selected_index=chosen["index"],
                                  rejected_candidates=chosen["rejected"],overlaps=overlaps,
                                  phase_contexts=dict(zip(parent.PROGRAMS,chosen["context_fingerprints"],strict=True)))}
    sources = [*PINS, Path(__file__).resolve().relative_to(ROOT),Path("scripts/prepare_g6_commit_permission.py"),
               Path("scripts/audit_g6_sc1_admission.py"),Path("scripts/prepare_g6_holdout.py"),parent.PLAN/"protocol.json",
               Path("scripts/g6_question_coordinate_fixture.py"),DESIGN/"README.md",DESIGN/"contrast.py",
               Path("scripts/check_route_acceptance.py"),Path("docs/plans/20261028_execution/protocol-freeze.json")]
    files["manifest.json"] = dict(schema="g6_question_coordinate_manifest_v1",status="DESIGN_FROZEN_NOT_AUTHORIZED",
            scope="offline G6 development; two simulated goals sharing public inputs, not four independent users",
            dispatch_argv=None,registered_slots_started_at_freeze=0,slots=slots,selection=rules,
            input_file_sha256={k:hashlib.sha256(parent.encode(v)).hexdigest() for k,v in files.items()},
            source_sha256={str(p):audit.sha(ROOT/p) for p in sources},source_tree_sha256=audit.identity(parent.source_identity()),
            code_entry="scripts.g6_question_coordinate_fixture.QuestionStudy",write_permission="allow in both arms; native CW1 only",
            phase_contexts=files["exposure.json"]["phase_contexts"],budget=caps,
            total_caps=dict(slots=4,frames=4*cfg["max_frames"],local_attempts=4*caps["local_attempts_per_slot"],
                       synthetic_tokens=4*caps["synthetic_tokens_per_slot"],wall_seconds=caps["supervisor_wall_seconds_batch"],
                       cloud_calls=0,paid_tokens=0,retries=0,replacements=0),
            results=dict(primary="Valid, delivered and independently verified nonzero speed P2 before freeze: I=1. Complete nonactivation, other coordinate, neutral or no eligible opportunity: I=0 with reason. Missing is not zero; invalid binding is failure.",
                joint="Both complete, speed I >= native I for both goals and strictly greater for at least one; otherwise not met. Missing pair: incomplete.",
                secondary="Report permission, actual writes, versions and safety separately. Frozen loss D=speed-native, two original equal-weight windows (45,75 frames); missing is not zero.",
                integrity="Match pre-question histories; verify the full comparable trace if questions coincide or are absent. Preserve nonactivation, nulls, adverse effects and missingness; no performance-based stop or replacement. No formal inference."),
            question_slots=[0,60,120,180,300,360,420,480],condition="at most one P2 replaces P1; never add a question",
            identity="stable slot and exclusive workspace; bind native run UUID at first open, no resume",
            runtime=dict(python=sys.executable,version=platform.python_version(),sqlite=sqlite3.sqlite_version,
                         system=platform.system(),machine=platform.machine(),packages={k:version(k) for k in
                         ("httpx","numpy","openai","pydantic","requests")}))
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode",required=True)
    sub.add_parser("prepare")
    for mode in ("check","check-live"):
        sub.add_parser(mode).add_argument("--sha256",required=True)
    args = parser.parse_args()
    prev = verify_parents()
    if args.mode == "check":
        audit.check_member(FROZEN,"manifest.json",args.sha256)
        audit.check_member(FROZEN,"exposure.json",audit.read(FROZEN/"manifest.json")["input_file_sha256"]["exposure.json"])
        snapshot = audit.read(FROZEN/"exposure.json")["snapshot"]
    else:
        gate = json.loads(subprocess.check_output([sys.executable,"-B","scripts/check_route_acceptance.py","--before","G6"],cwd=ROOT))
        require(gate["validation_status"] == "PASS" and gate["stage_status"]["G6"] == "IN_PROGRESS"
                and gate["stage_status"]["G7"] == "NOT_STARTED","G6 preparation gate")
        snapshot = exposure(prev)
    files = make_files(snapshot)
    parent.save_or_check(files,FROZEN,"prepare" if args.mode=="prepare" else "check",getattr(args,"sha256",None))
    print("DESIGN_FROZEN_NOT_AUTHORIZED",audit.sha(FROZEN/"manifest.json"),"no dispatch")


if __name__ == "__main__":
    main()
