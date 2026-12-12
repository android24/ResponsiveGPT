"""Seal the new, not-yet-authorized draft and its preparation evidence once."""
import json
import subprocess
from pathlib import Path
from audit import HERE, ROOT, EXPECTED, pair, read, review, hashfile


if __name__=="__main__":
    if review()!=read(HERE/"admission-review.json"):
        raise ValueError("Admission evidence does not reproduce")
    if "Ran 92 tests" not in (HERE/"combined-regression.log").read_text() or "\nOK\n" not in (HERE/"combined-regression.log").read_text():
        raise ValueError("Missing combined regression")
    files={str(f.relative_to(HERE)):hashfile(f) for f in sorted(HERE.rglob("*")) if f.is_file()
           and "__pycache__" not in f.parts and f.name not in ("manifest.json",".DS_Store")}
    paths=[pair.FRESH_DESIGN,pair.PRIOR_LIVE,pair.HOST_WINDOW,pair.DEST,
           *map(Path,read(HERE/"admission-review.json")["changed_execution_sources"]),
           Path("tests/test_g6_presend_pair.py")]
    raw={str(f.relative_to(ROOT)):hashfile(f) for f in sorted((ROOT/pair.FRESH_DEST).parent.iterdir()) if f.is_file()}
    manifest=dict(scope="New independent technical pair 0002; offline preparation, zero inference, not G7.",
                  plan_sha256=EXPECTED,base_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
                  files=files,inputs={str(p):hashfile(ROOT/p) for p in paths},raw=raw)
    with (HERE/"manifest.json").open("x") as out:
        print(json.dumps(manifest,indent=2),file=out)
    print(hashfile(HERE/"manifest.json"),len(files),len(raw))
