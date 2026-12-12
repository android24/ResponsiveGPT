"""Run the v2 CLI over the sealed DEV-03 controls and all 15 historical slots."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from tests.test_g6_qualified_report import app, cal, challenge, invoke
from scripts.audit_g6_development_exposure import guard


def verify():
    old = cal.HERE
    manifest = cal.data(old/"SHA256SUMS","04d6d7916a88ff5f724a0b362f2e815b92e0aec7859d6e6d9ebf92bbc6a9b1a8")
    for line in manifest.decode().splitlines():
        digest, path = line.split("  ",1)
        cal.data(ROOT/path,digest)
    prior = cal.read(old/"review.json")
    require = cal.require
    forced = challenge((20,12,58))
    w = forced["windows"][0]
    ref = prior["challenges"]["forced"]
    require(forced["preference_loss"] is None and forced["identification_interval"] == ref["qualified_interval"] and
            forced["raw_behavior_loss"] == ref["raw_development_reducer_value"] and w["status"] == "constraint_limited" and
            w["constraint_limited_frames"] == ref["projected_window_frames"] and w["eligible_frames"] == 45 and
            forced["safety"]["observed_frames"] == forced["safety"]["declared_frames"] == 300, "forced counterexample")
    mixed = challenge((20,8,60))
    mw = mixed["windows"][0]
    require(mw["eligible_frames"] == prior["challenges"]["mixed_speed"]["physically_valid"] and
            mw["declared_frames"] == 45 and mixed["preference_loss"] is None, "mixed-speed counterexample")
    write = invoke("write-context")
    archived_cells = cal.read(app.SEALED, app.SEALED_SHA)["cells"]
    deltas = {}
    for k,v in write["cells"].items():
        require(all(v[m] == archived_cells[k][m] for m in ("allow","block","delta"))
                and v["identification_interval"] == [v["delta"]]*2, "changed matched comparison: " + k)
        deltas[k] = v["delta"]
    roots = {"write_eight":cal.WRITE,"public_five":cal.PUBLIC/"runs","real_pair_0002":cal.PAIR/"runs"}
    results = {}
    total = frames = 0
    for group, slots in prior["sealed_development"].items():
        results[group] = {}
        for sid, reference in slots.items():
            root = roots[group]/sid
            actual = invoke("slot", root)
            if group == "write_eight":
                require(actual == write["slots"][sid], "slot and batch report disagree")
                receipt = cal.read(cal.WRITE/(sid+"-review.json"))["report"]
                legacy = [w["score"] for w in receipt["frozen_windows"]]
                point = receipt["frozen_loss"]
            else:
                legacy_phase = (cal.read(root/"g6-development-result.json")["frozen_evaluation"] if group == "real_pair_0002"
                                else cal.read(root/"offline-frozen-score.json"))
                legacy = [w["raw_behavior"] for w in legacy_phase["windows"]]
                point = legacy_phase["value"]
                require(actual["safety"] == legacy_phase["safety"], "changed native safety counts")
            require(actual["status"] == "observed" and actual["preference_loss"] == point
                    and actual["identification_interval"] == [point,point], "changed frozen phase loss")
            for w,raw,oracle in zip(actual["windows"],legacy,reference,strict=True):
                require(w["raw_behavior"]["observed"] == raw["observed"] and w["raw_behavior"]["losses"] == raw["losses"] and
                        w["preference_loss"] == raw["value"] == w["raw_behavior"]["value"] and
                        cal.near(w["preference_loss"],oracle["loss"]) and w["status"] == oracle["qualified"] and
                        w["eligible_frames"] == oracle["frames"] == w["declared_frames"], "changed historical window")
                total += 1
                frames += w["eligible_frames"]
            results[group][sid] = dict(preference_loss=point, windows=[w["preference_loss"] for w in actual["windows"]],
                                       input_sha256=actual["input_sha256"])
    require((sum(map(len,results.values())),total,frames) == (15,30,1800), "incomplete historical comparison")
    return dict(schema=app.VERSION, technical="PASS_DEVELOPMENT_REPORT_ONLY", scientific="NOT_EVALUATED",
                model_calls=0,new_research_units=0, historical_slots=15, historical_windows=total,
                historical_window_frames=frames, exact_window_score_changes=0, sealed_pairs=deltas,
                forced=dict(raw=forced["raw_behavior_loss"], qualified=forced["preference_loss"],
                            interval=forced["identification_interval"],
                            limited_frames=forced["windows"][0]["constraint_limited_frames"], safety=forced["safety"]),
                mixed_speed=dict(eligible=mw["eligible_frames"],declared=mw["declared_frames"],loss=mixed["preference_loss"]),
                historical=results)


if __name__ == "__main__":
    sys.addaudithook(guard)
    print(json.dumps(verify(),indent=2,allow_nan=False,sort_keys=True))
