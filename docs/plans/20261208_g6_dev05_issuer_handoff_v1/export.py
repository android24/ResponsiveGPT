"""Export only public frozen plan bytes. Never prepare a ledger, grant, release or run."""
import argparse
import json
from pathlib import Path
import sys

from responsivegpt.application import g6_native_routing as routing, g6_sdk_release as sdk
from responsivegpt.domain.preference_state import content_hash
from scripts import g6_dev05_research_evaluator as ev
from scripts.audit_g6_dev05_evaluator_handoff import guard
from scripts.provision_g6_dev05_money import digest, encode, new_file, require

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SNAPSHOT = HERE/"unsigned-plan.json"


def export():
    # Same native public records used by the slot verifier, not previous experiment outputs.
    rows = list(ev.native.inputs())
    catalog = ev.public_catalog()
    binding = rows[0][1]
    require(content_hash(binding)==routing.MODEL_BINDING_SHA and all(b==binding for _,b,_ in rows),
            "model/resource bindings differ")
    slots = [slot for _,_,slot in rows]
    require([s["slot_id"] for s in slots]==list(catalog) and len(slots)==10,"roster mismatch")
    for s in slots:
        require(digest(encode(s))==catalog[s["slot_id"]]["public_slot_sha256"] and
                routing.select(routing.SCOPE,s).arm==s["arm"],"changed public slot")
    contract = sdk.manifest_contract()
    for name,path in (("design","docs/plans/20261205_g6_dev05_pilot_design_v1/design.json"),
                      ("draw","docs/plans/20261206_g6_dev05_first_draw_v1/receipt.json")):
        require(digest((ROOT/path).read_bytes())==contract[name+"_sha256"],"changed "+name)
    return encode(dict(scope=routing.SCOPE,binding=binding,slots=slots,execution=contract))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--create-once",action="store_true")
    args = parser.parse_args()
    sys.addaudithook(guard)
    raw = export()
    if args.create_once:
        new_file(SNAPSHOT,raw)
    require(SNAPSHOT.read_bytes()==raw,"archived plan differs from this checkout")
    p = json.loads(raw)
    print(json.dumps(dict(plan_sha256=digest(raw),contract_code=p["execution"]["code_sha256"],
        model=p["binding"]["chat_model"],limits=p["execution"]["limits"],signed=False,dispatchable=False)))
