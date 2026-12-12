# Read-only dispatch check

From the repository root; runs no SDK or account query.

```sh
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,json,hashlib;from pathlib import Path;from scripts.audit_g6_dev05_evaluator_handoff import guard;sys.addaudithook(guard);from responsivegpt.application import g6_native_routing as route
def pinned(path,digest):
    data=Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest()!=digest: raise ValueError("public input drift")
    return json.loads(data)
base="docs/plans/20261206_g6_dev05_first_draw_v1/"
rec=pinned(base+"receipt.json","4cc61628cd5dc6062f9c705959137a903412b906d781ed2ff7dbdad5c1811c1e")
units=pinned(base+"public-inputs.json",rec["package_sha256"]["public-inputs.json"])["units"]
design=pinned("docs/plans/20261205_g6_dev05_pilot_design_v1/design.json",rec["design_sha256"])
preference=pinned("docs/verification/20261206_g6_dev05_funding_preference_v1/preference.json","6c7c7ae28d1832aa6cc1d3183b7519d819070d886323b741f9d0060cb816e53d")
assert preference["selected_option"]=="A" and len(units)==2 and len(design["order_within_each_unit"])==5
rows=[]
for u in units:
    for arm in design["order_within_each_unit"]:
        slot=dict(unit_id=u["unit"],arm=arm,slot_id=u["unit"]+"__"+arm)
        try: route.reject_dispatch(route.SCOPE,slot)
        except PermissionError as e:
            if str(e)!="DEV-05 native selection is offline only; no dispatch": raise
            rows.append([slot["slot_id"],str(e)])
        else: raise SystemExit("unexpected dispatch eligibility: stop for review")
print(json.dumps(dict(test="direct native scope/slot guard only",scope=route.SCOPE,raw_preference_sha256="6c7c7ae28d1832aa6cc1d3183b7519d819070d886323b741f9d0060cb816e53d",public_inputs_sha256=rec["package_sha256"]["public-inputs.json"],design_sha256=rec["design_sha256"],native_guard_sha256=hashlib.sha256(Path("src/responsivegpt/application/g6_native_routing.py").read_bytes()).hexdigest(),slots=rows,blocked=len(rows),model_calls=0,research_slots_started=0),indent=2))'
```
