"""Seal terminal bytes only; nonempty SQLite WALs are part of the result."""
from hashlib import sha256
import json
import subprocess
from review import HERE, ROOT, DAY, EXPECTED, verify


def hashes(directory, base):
    result={}
    for p in sorted(directory.rglob("*")):
        if (not p.is_file() or p.name in ("manifest.json",".DS_Store") or "__pycache__" in p.parts
                or p.name.endswith("-shm") or p.name.endswith("-wal") and p.stat().st_size==0):
            continue
        with p.open("rb") as f:
            digest=sha256()
            for chunk in iter(lambda:f.read(1024*1024),b""):
                digest.update(chunk)
        result[str(p.relative_to(base))]=digest.hexdigest()
    return result


if __name__=="__main__":
    frozen=json.loads((HERE/"terminal-review.json").read_bytes())
    checked=json.loads(json.dumps(verify()))
    if {k:v for k,v in frozen.items() if k!="at"}!={k:v for k,v in checked.items() if k!="at"}:
        raise ValueError("Terminal review no longer matches its records")
    parent=HERE.parent/"20261129_g6_presend_real_pair_v1/manifest.json"
    parent_sha=sha256(parent.read_bytes()).hexdigest()
    if parent_sha!="475c418f24c0437768c97426f133bc46f622817f27d275c14b8727d41b70ff03":
        raise ValueError("Admission seal changed")
    record=dict(scope="G6 real technical pair only; no efficacy or formal evidence",
                base_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
                source_identity_in_plan=EXPECTED,admission_sha256=parent_sha,
                files=hashes(HERE,HERE),raw=hashes(DAY,ROOT),
                historical_real_pairs="0/4 separate",scientific_support="NOT_EVALUATED")
    with (HERE/"manifest.json").open("x") as f:
        print(json.dumps(record,indent=2),file=f)
    print(sha256((HERE/"manifest.json").read_bytes()).hexdigest(),len(record["files"]),len(record["raw"]))
