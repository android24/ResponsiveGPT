"""Independent manifest, actual frame-clock, and sensitivity checks; no model dispatch."""
import argparse
import csv
import gzip
from hashlib import sha256
import io
import json
from math import ceil
from pathlib import Path


def check(ok, message):
    if not ok:
        raise ValueError(message)


def verify(report, archive):
    sources = report["inputs_sha256"].copy()
    extra = {}

    def raw(path, digest):
        data = (archive / path).read_bytes()
        check(sha256(data).hexdigest() == digest, "archive hash: " + path)
        extra[path] = digest
        return data

    def source(path):
        return json.loads(raw(path, sources[path]))

    refs = source("docs/verification/20261127_g6_r4_cloud_entry_v1/draft-members.json")
    csv_path = "docs/plans/20261127_g6_r4_cloud_development_v2/run-manifest.csv"
    slots = list(csv.DictReader(io.StringIO(raw(csv_path, refs[csv_path]).decode())))
    status = report["r4_live"]
    check([x["slot_id"].rsplit("__", 1)[-1] for x in slots] == [r["arm"] for r in status["rows"]],
          "slot order")
    for r in slots:
        check(report["reference_caps_by_arm"][r["arm"]] ==
              {k:int(r[v]) for k,v in (("attempts","max_attempts"),("budget_tokens","max_tokens"),("wall_s","max_wall_time_s"))}
              and (r["adaptation_frames"], r["frozen_frames"]) == ("600","300"), "CSV limits")
    old_dir = "docs/verification/20261123_g6_cloud_live_v10"
    seal = source(old_dir + "/manifest.json")
    trajectory = "raw/runs/dev-cloud-v7-0005__full__v10/trajectory.jsonl.gz"
    rows = [json.loads(line) for line in gzip.decompress(raw(old_dir+"/"+trajectory, seal["files"][trajectory])).splitlines()]
    check([r["source_frame"] for r in rows] == list(range(900)), "noncontiguous trajectory")
    end_counts = []
    for low, high, count in [(3,12,45),(42,57,75)]:
        ids = [r["source_frame"] for r in rows if r["episode_id"] == "episode:2"
               and low <= r["execution"]["outcome"]["episode_time_s"] < high]
        check(len(ids) == count, "missing clock sample")
        end_counts.append(max(ids) + 1)
    for scenario in report["clock_only"]:
        check(scenario["windows_physically_covered"] == sum(n <= scenario["frames"] for n in end_counts),
              "prefix coverage")
    live = source("docs/verification/20261128_g6_r4_cloud_live_v2/live-content-review.json")
    by_channel = live["records"][0]["requests"]["by_context"]
    cc = status["cost"]
    check(sum(x["attempts"] for x in by_channel.values()) == cc["attempts"]
          and sum(x.get("known_total_tokens",0) for x in by_channel.values()) == cc["known_tokens"]
          and sum(x.get("reserved_tokens",0) for x in by_channel.values()) + cc["known_tokens"] == cc["budget_tokens"],
          "channel total mismatch")
    # These scenarios vary one resource at a time; neither is a latency model.
    stress = {}
    for arm, cap in report["reference_caps_by_arm"].items():
        hist = [r for r in report["historical_complete_slots"].values() if r["arm"] == arm]
        stress[arm] = dict(n=len(hist),
                          min_terminal_extra_prompt_tokens_per_chat=min((cap["budget_tokens"]-r["budget_tokens"])//r["chat"] for r in hist),
                          token_limit_exceeded_if_prompt_plus_5_percent=sum(r["budget_tokens"]+ceil(.05*r["prompt"])>cap["budget_tokens"] for r in hist),
                          time_limit_exceeded_if_serial_wall_plus_one_second_per_chat=sum(r["wall_s"]+r["chat"]>cap["wall_s"] for r in hist))
    return dict(check="OFFLINE_PASS_ONLY", extra_input_sha256=extra, clock_end_prefix_counts=end_counts,
                known_cloud_tokens_by_context={k:v.get("known_total_tokens",0) for k,v in by_channel.items()},
                sensitivity_old_complete_slots_only=stress)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive", required=True, type=Path)
    p.add_argument("--report", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    args = p.parse_args()
    result = verify(json.loads(args.report.read_text()), args.archive)
    with args.output.open("x") as out:
        json.dump(result, out, indent=2)
        out.write("\n")
