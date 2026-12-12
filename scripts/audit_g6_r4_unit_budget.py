"""Cost one matched R4 development unit without calling or importing a runner."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ENTRY = "docs/verification/20261127_g6_r4_cloud_entry_v1"
LIVE = "docs/verification/20261128_g6_r4_cloud_live_v2"
PLAN = "docs/plans/20261127_g6_r4_cloud_development_v2/development-plan.json"
OLD = "docs/verification/20261125_g6_decision_v1/analysis.json"
ARMS = ("fixed_profile", "full_history_direct", "transparent_update",
        "respond_pattern_plus_transparent", "full")
PINS = {
    f"{ENTRY}/manifest.json": "a64b3de41123aed38120a208462c8a4ad69621a60d68bc32f9e833ec065d9bb9",
    f"{LIVE}/manifest.json": "f81f32779ebf770b40e893c5593f3dae330d29622ba51cdb8ff91fe94c6fe410",
    OLD: "eaae8178f451c1d2a8117b7b7be7f23756f734e321cfac4d2b2c8428baf617cf",
}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def meter(totals):
    check({"attempts", "chat_attempts", "local_attempts", "known_total_tokens",
           "known_prompt_tokens", "known_completion_tokens", "reserved_tokens",
           "local_embedding_reserved_tokens"} <= totals.keys(), "incomplete slot cost record")
    def count(field):
        value = totals.get(field, 0)
        check(type(value) is int and value >= 0, f"invalid {field}")
        return value

    attempts, chat, local = map(count, ("attempts", "chat_attempts", "local_attempts"))
    known, reserved, embed = map(count, ("known_total_tokens", "reserved_tokens", "local_embedding_reserved_tokens"))
    prompt, completion = count("known_prompt_tokens"), count("known_completion_tokens")
    check(attempts == chat + local and embed <= reserved and known == prompt + completion, "ledger totals")
    return dict(attempts=attempts, chat=chat, embeddings=local, prompt=prompt,
                cached_prompt=count("known_cached_tokens"), completion=completion, known_tokens=known,
                local_reserve=embed, other_reserve=reserved - embed, budget_tokens=known + reserved)


def prefix_windows(frames):
    """Only clock coverage; not all physically present windows are scoreable."""
    check(type(frames) is int and 0 <= frames <= 900, "invalid frame prefix")
    # Outcomes are timestamped AFTER each step, at 1/5, 2/5, ... seconds.
    # Windows exclude the right endpoint, so their final outcomes are 59/5 and 284/5.
    return sum(frames >= end for end in (659, 884))


def caps_for(plan):
    slots = plan["slots"]
    check(tuple(s["arm"] for s in slots) == ARMS and len({s["unit_id"] for s in slots}) == 1
          and len({s["slot_id"] for s in slots}) == len(ARMS), "not one ordered matched unit")
    caps = {}
    for s in slots:
        cfg = s["public_execution"]
        lim = cfg["run_limits"]
        check(cfg["max_frames"] == 900 and lim["stop_on_unresolved"] is True, "slot contract")
        caps[s["arm"]] = dict(attempts=lim["max_attempts"], budget_tokens=lim["max_tokens"],
                              wall_s=plan["binding"]["max_wall_time_s"])
    b = plan["budgets"]
    check(b["max_parallel_slots"] == 1 and "no resume/retry/replacement" in plan["stop_policy"],
          "unexpected stop/ordering policy")
    for field, total in [("attempts", "max_attempts"), ("budget_tokens", "max_tokens"), ("wall_s", "max_wall_time_s")]:
        check(all(type(c[field]) is int and c[field] > 0 for c in caps.values())
              and sum(c[field] for c in caps.values()) == b[total], "batch cap mismatch: " + total)
    return caps


def audit(archive):
    sources = {}

    def read(rel, expected):
        rel = str(rel)
        path = ROOT / rel
        if not path.is_file():
            path = archive / rel
        data = path.read_bytes()
        check(sha256(data).hexdigest() == expected, "digest mismatch: " + rel)
        sources[rel] = expected
        return json.loads(data)

    def members(folder, seal):
        def load(filename):
            return read(f"{folder}/{filename}", seal["files"][filename])
        return load

    entry, live = [members(d, read(f"{d}/manifest.json", PINS[f"{d}/manifest.json"])) for d in (ENTRY, LIVE)]
    plan_hash = entry("draft-members.json")[PLAN]
    plan, fixture, batch, pairs = read(PLAN, plan_hash), entry("verification-final.json"), live("live-content-review.json"), live("candidate-review.json")
    caps = caps_for(plan)
    check(batch["plan_sha256"] == plan_hash == pairs["plan_sha256"]
          and pairs["full"]["candidate_method"] == plan["candidate"]["method_hash"], "R4 plan mismatch")
    check(tuple(r["arm"] for r in fixture["arms"]) == ARMS and fixture["external_requests"] == 0
          and fixture["physical_frames"] == 4500 and all(r["frames"] == 900 for r in fixture["arms"]),
          "fixture not a complete offline unit")
    fixture_requests = {r["arm"]: dict(total=r["attempts"], embedding_fixture=r["unmetered_embeddings"],
                        chat_fixture=r["attempts"] - r["unmetered_embeddings"]) for r in fixture["arms"]}
    live_rows = batch["records"]
    check([r["slot_id"] for r in live_rows] == [r["slot_id"] for r in plan["slots"]]
          and [r["batch_status"] for r in live_rows] == ["FAILED"] + ["NOT_STARTED_BATCH_STOP"] * 4,
          "R4 actual statuses")
    r = live_rows[0]
    cost = meter(r["requests"]["totals"])
    check(cost == meter(batch["totals"]) and batch["totals"]["unresolved_requests"] == len(r["requests"]["unresolved"]) == 1
          and cost["other_reserve"] == r["requests"]["unresolved"][0]["reservation"], "unresolved balance")
    evidence = []
    for row in live_rows:
        tr = row.get("trajectory")
        score = tr["frozen"] if tr else row["declared_missing_frozen"]
        frames = tr["frames"] if tr else 0
        windows = score["observed_window_count"]
        check(windows <= prefix_windows(frames) and score["status"] == "censored", "R4 window mismatch")
        evidence.append(dict(arm=row["arm"], status=row["batch_status"], frames=frames, observed_windows=windows))
    check(pairs["observed_pair_count"] == 0, "unexpected R4 completed pair")

    old = read(OLD, PINS[OLD])
    declared = {r["slot_id"]: r for r in old["outcomes"]}
    complete = {}
    for item in old["source_archives"]:
        seal = item["manifest"]
        folder = Path(seal["path"]).parent
        load = members(folder, read(seal["path"], seal["sha256"]))
        reviews = load("live-content-review.json")
        for row in reviews["records"]:
            if row["batch_status"] != "COMPLETED":
                continue
            sid = row["slot_id"]
            expected = declared[sid]
            check(expected["source_batch"] == item["version"] and expected["observed"]
                  and expected["arm"] == row["arm"] and expected["unit_id"] == row["unit_id"]
                  and sid not in complete, "old completed slot identity")
            summary = load(f"raw/runs/{sid}/summary.json")
            spent = meter(row["requests"]["totals"])
            check(all(spent[key] == summary["cost"][field] for key, field in
                      (("attempts", "attempts"), ("known_tokens", "known_tokens")))
                  and spent["budget_tokens"] == summary["cost"]["known_tokens"] + summary["cost"]["reserved_tokens"]
                  and summary["source_frames"] == 900 and summary["technical_complete"]
                  and math.isfinite(summary["wall_elapsed_s"]) and summary["wall_elapsed_s"] > 0,
                  "old slot cost/time mismatch")
            complete[sid] = dict(unit=row["unit_id"], arm=row["arm"], **spent, wall_s=summary["wall_elapsed_s"])
    check(set(complete) == {sid for sid, r in declared.items() if r["observed"]}, "complete cohort mismatch")
    arm_refs, unit_refs = {}, {}
    measures = ("attempts", "chat", "embeddings", "known_tokens", "budget_tokens", "wall_s")
    for arm in ARMS:
        rows = [r for r in complete.values() if r["arm"] == arm]
        arm_refs[arm] = dict(n=len(rows), ranges={k: [min(r[k] for r in rows), max(r[k] for r in rows)] for k in measures},
                             min_headroom={k: caps[arm][k] - max(r[k] for r in rows) for k in caps[arm]})
    for unit in sorted({r["unit"] for r in complete.values()}):
        rows = [r for r in complete.values() if r["unit"] == unit]
        if {r["arm"] for r in rows} == set(ARMS) and len(rows) == len(ARMS):
            unit_refs[unit] = {k: sum(r[k] for r in rows) for k in measures}
    batch_caps = {k: sum(x[k] for x in caps.values()) for k in caps["full"]}
    return dict(status="OFFLINE_RESOURCE_REVIEW_ONLY", inputs_sha256=sources,
                candidate_method=plan["candidate"]["method_hash"], plan_sha256=plan_hash,
                reference_caps_by_arm=caps, reference_caps_unit=batch_caps,
                offline_fixture_attempts_by_arm=fixture_requests,
                r4_live=dict(cost=cost, elapsed_s=batch["elapsed_seconds"], rows=evidence, unresolved=1,
                             observed_complete_pairs=0, new_authorization=False),
                historical_complete_slots=complete, historical_arm_reference=arm_refs, historical_complete_units=unit_refs,
                no_joint_observation_composite_high={k: sum(arm_refs[a]["ranges"][k][1] for a in ARMS) for k in measures},
                stop_before_success=[dict(stopped_in=arm, prior_slots_completed=i,
                                          previous_windows_if_scoreable=2*i, later_slots_unstarted=4-i,
                                          declared_slots=5, usable_full_pairs=0,
                                          cumulative_cap_through_stop={k:sum(caps[a][k] for a in ARMS[:i+1]) for k in batch_caps})
                                     for i, arm in enumerate(ARMS)],
                clock_only=[dict(frames=f, windows_physically_covered=prefix_windows(f),
                                 full_trajectory=f == 900) for f in (600,658,659,725,883,884,899,900)],
                outcome=dict(complete_r4_cloud_units=0, formal_N=None, retry=False, launch=False,
                             money_cost=None, completion_probability=None, new_calls=0))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = audit(args.archive)
    with args.output.open("x") as out:
        json.dump(result, out, indent=2, allow_nan=False)
        out.write("\n")
