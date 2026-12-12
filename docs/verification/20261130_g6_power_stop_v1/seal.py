"""Create the offline audit manifest once, after checking the recorded result."""
import json
import re
import subprocess
from review import ROOT,HERE,LIVE_SHA,check,digest,read,review


def main():
    result=review()
    check(result==read(HERE/"review.json"),"review output drift")
    log=(HERE/"regression.log").read_text()
    check(re.search(r"^Ran 12 tests in [0-9.]+s\n\nOK$",log,re.M) and
          len(re.findall(r"^test_.* \.\.\. ok$",log,re.M))==12,"missing regression evidence")
    files={p.name:digest(p) for p in sorted(HERE.iterdir()) if p.is_file() and p.name!="manifest.json"}
    inputs=["scripts/g6_power_trace.py","tests/test_g6_power_trace.py","tests/test_g6_power_continuation.py",
            "tests/test_g6_presend_pair.py","src/responsivegpt/application/g6_host_runtime.py",
            "docs/verification/20261129_g6_presend_real_pair_live_v1/manifest.json"]
    bundle=dict(scope="historical host power attribution and local passive diagnostics only",files=files,
        inputs={k:digest(ROOT/k) for k in inputs},prior_terminal_sha256=LIVE_SHA,
        base_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
        method_or_protection_changed=False,cloud_model_calls=0)
    with (HERE/"manifest.json").open("x") as f:
        print(json.dumps(bundle,indent=2),file=f)
    print(digest(HERE/"manifest.json"),len(files))


if __name__=="__main__":
    main()
