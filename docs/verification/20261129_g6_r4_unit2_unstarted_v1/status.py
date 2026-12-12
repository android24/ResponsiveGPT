"""Read public counters only, using the same definitions as the parent batch."""
from datetime import datetime
import json
from pathlib import Path
from runpy import run_path
import sys
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
FOLDER = HERE.parents[2] / "docs/plans/20261129_g6_r4_unit2_unstarted_v1"
counts = run_path(str(HERE.parent / "20261129_g6_r4_unit2_dispatch_v1/status.py"))["counts"]


def snapshot():
    state = json.loads((FOLDER / "batch-status.json").read_bytes())
    rows = [dict(slot=r["slot_id"], status=r["status"], **counts(FOLDER / "runs" / r["slot_id"])) for r in state["runs"]]
    return dict(at=datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds"),
                plan_sha256=state["plan_sha256"], rows=rows)


if __name__ == "__main__":
    report = json.dumps(snapshot(), indent=2)
    if len(sys.argv) > 1:
        with (HERE / sys.argv[1]).open("x") as stream:
            print(report, file=stream)
    print(report)
