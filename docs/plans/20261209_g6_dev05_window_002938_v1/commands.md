# Executed locally

No operator private key read, no signing and no paid preflight in these calls. prepare-book was offered to the owner, not executed by the assistant. No archived screenshot copied.

```sh
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/plans/20261208_g6_dev05_issuer_handoff_v1/export.py
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,json,hashlib,os;from decimal import Decimal as D;from pathlib import Path;from scripts import provision_g6_dev05_money as o;from scripts.g6_dev05_production_handoff import deployment_key;from scripts.g6_dev05_issuer_setup import public_bytes
def readref(path,digest):
 raw=Path(path).read_bytes();assert hashlib.sha256(raw).hexdigest()==digest;return json.loads(raw)
keys=readref("docs/verification/20261209_g6_dev05_role_keys_v1/receipt.json",sys.argv[1])["stdout"]["roles"];raws=dict(authority=deployment_key());raws.update((k,public_bytes(Path.home()/(".responsivegpt-dev05-"+k)/(k+".pub"),os.getuid())) for k in ("enrollment","evaluator"));assert all(o.digest(raws[k])==v["sha256"] for k,v in keys.items()) and len(set(raws.values()))==3
active=json.loads(Path("docs/plans/20261028_execution/evidence/DEV-05.json").read_bytes());pref=active["funding_preference_v1"];caps=readref(pref["path"],pref["sha256"])["preferred_caps_usd"];display=active["account_display_v1"];rates=readref(display["path"],display["sha256"])["crossed_out_usd_per_million"];fund=readref("docs/verification/20261209_g6_dev05_balance_coverage_v1/receipt.json",sys.argv[2]);assert fund["amounts"]["snapshot_covers_cap"] and D(caps["entire_pilot"])==D(fund["amounts"]["cap_usd"])
plan=Path("/Users/gongfujun/.codex/worktrees/1441/ResponsiveGPT/runs/g6_dev05_20261209_002938/development-plan.json");grant=dict(purpose="prepare_money_book_only_v1",plan_path=str(plan),plan_sha256=fund["unsigned_plan_sha256"],enrollment_public_key=raws["enrollment"].hex(),not_before=1796747378,expires_at=1796765378);n=lambda v,m:int((D(v)*D(m)).to_integral_exact());grant.update(input_rate=n(rates["input"],1000),output_rate=n(rates["output"],1000),slot_cap=n(caps["per_slot"],10**9),unit_cap=n(caps["per_unit"],10**9),batch_cap=n(caps["entire_pilot"],10**9),covered_nano_usd=n(caps["entire_pilot"],10**9));assert set(grant)==o.FIELDS and grant["expires_at"]-grant["not_before"]==18000;print(json.dumps(grant,sort_keys=True,indent=2))' 6f810d2f0addc62509fd8f7dc56b5e60bdfa84cd4d0f3c2c143df37424120dac 4809a0793f9afe1dba56613cc20ebf611656d9061125c1ff79af6232898b45b9
cp docs/plans/20261208_g6_dev05_issuer_handoff_v1/unsigned-plan.json runs/g6_dev05_20261209_002938/development-plan.json
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/plans/20261209_g6_dev05_window_002938_v1/owner_step.py status
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import json,runpy,sys;from pathlib import Path;from unittest.mock import patch;from scripts.audit_g6_dev05_evaluator_handoff import guard;sys.addaudithook(guard);from responsivegpt.interface import g6_cloud_development as native;mod=runpy.run_path("docs/plans/20261209_g6_dev05_window_002938_v1/owner_step.py");check=mod["check"];_,g,path,_=check();slot=json.loads(path.read_bytes())["slots"][0]["slot_id"];assert sorted(p.name for p in path.parent.iterdir())==["development-plan.json"]
with patch.object(native,"slot_config",side_effect=AssertionError("unexpected slot admission")) as lookup:
 try: native.execute_slot(path,path.with_name("authorization.json"),slot)
 except PermissionError as exc: assert str(exc)=="DEV-05 native selection is offline only; no dispatch";print("ordinary first slot refused before config")
 else: raise AssertionError("unanticipated dispatch")
 lookup.assert_not_called()
for t in (g["not_before"]-1,g["expires_at"]):
 with patch("time.time",return_value=t):
  try: check()
  except PermissionError as exc: assert "window closed" in str(exc)
  else: raise AssertionError("invalid time accepted")
assert sorted(p.name for p in path.parent.iterdir())==["development-plan.json"]; print("both invalid time boundaries refused; no slot, grant signature, ledger or release present")'
shasum -a 256 -c docs/plans/20261209_g6_dev05_window_002938_v1/SHA256SUMS
git diff --check
```

The deadline/first-refusal probe is an as-of check of a fresh directory; do not run it against a batch which has subsequently been provisioned. Old receipts are retained. Window and grant are bound to fixed Unix seconds; no replacement planned.
