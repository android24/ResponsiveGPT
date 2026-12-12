from hashlib import sha256
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RUN = ROOT / "docs/plans/20261129_g6_r4_unit2_unstarted_v1"


def hashes(folder, relative):
    return {str(p.relative_to(relative)):sha256(p.read_bytes()).hexdigest() for p in sorted(folder.rglob("*"))
            if p.is_file() and p.name not in ("manifest.json", ".DS_Store") and "__pycache__" not in p.parts
            and not p.name.endswith("-shm") and not (p.name.endswith("-wal") and p.stat().st_size == 0)}


review = json.loads((HERE / "review.json").read_bytes())
assert [r["frames"] for r in review["supplement"]] == [255, 0, 0, 0]
assert not review["paired_observed_full_vs"] and review["scientific_support"] == "NOT_EVALUATED"
assert "Ran 52 tests" in (HERE/"regression.log").read_text() and (HERE/"regression.log").read_text().rstrip().endswith("OK")
plan = json.loads((RUN / "development-plan.json").read_bytes())
assert review["plan_sha256"] == sha256((RUN / "development-plan.json").read_bytes()).hexdigest()
assert all(sha256((ROOT/k).read_bytes()).hexdigest()==h for k,h in plan["source_sha256"].items())
manifest = dict(scope="Terminal four-unstarted supplement, 255 frames, 0/4 pairs; no further dispatch.",
                base_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
                files=hashes(HERE,HERE),raw=hashes(RUN,ROOT), source_identity_in_plan=review["plan_sha256"],
                parent=plan["continuation"], formal_result=False)
with (HERE/"manifest.json").open("x") as out:
    print(json.dumps(manifest,indent=2), file=out)
print(sha256((HERE/"manifest.json").read_bytes()).hexdigest(),len(manifest["files"]),len(manifest["raw"]))
