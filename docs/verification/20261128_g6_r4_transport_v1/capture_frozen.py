"""Keep the exact read-only database bytes used by the runtime's per-frame freeze check."""
import gzip
import hashlib
import json
from pathlib import Path


def capture(source, dest):
    freeze=json.loads((source/"freeze-capsule.json").read_bytes())
    data=(source/"preferences.sqlite").read_bytes()
    if hashlib.sha256(data).hexdigest()!=freeze["preference_store_sha256"] or (source/"preferences.sqlite").stat().st_mode & 0o222:
        raise ValueError("Preference store has not completed the read-only handoff")
    with (dest/"preferences.frozen.sqlite.gz").open("xb") as out:
        out.write(gzip.compress(data,mtime=0))


if __name__=="__main__":
    import time
    output=Path(__file__).resolve().parent/"bridge-verified"
    cfg=json.loads((output/"fixed_profile/config.json").read_bytes())
    runs=Path(cfg["g6_binding"]["plan_path"]).parent/"runs"
    for arm in ("fixed_profile","full_history_direct","transparent_update","respond_pattern_plus_transparent","full"):
        root=runs/("dev-cloud-r4-0001__"+arm)
        for _ in range(160):
            if (root/"freeze-capsule.json").is_file():
                capture(root,output/arm)
                print(arm,flush=True)
                break
            if not runs.exists():
                raise RuntimeError("Temporary study ended before raw snapshot capture")
            time.sleep(.25)
        else:
            raise RuntimeError("Freeze boundary did not arrive")
