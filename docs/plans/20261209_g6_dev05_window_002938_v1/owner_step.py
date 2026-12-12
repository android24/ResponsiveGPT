"""One fixed preparation grant. The operator signs locally; no cloud, targets or slot runner."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from scripts import provision_g6_dev05_money as owner
from scripts.g6_dev05_production_handoff import deployment_key, sdk
from scripts.g6_dev05_issuer_setup import VAULT, PRIVATE

HERE = Path(__file__).resolve().parent
PIN = "0e309816ee0f86027d41f965f2c0a0a09babd548fbb53b4eae924689a27d1d7a"
AUTHORITY = "0b306b3346778a97d5a9b6b119b715a63766dcc05a4b7e9202d3cccc2c6693e8"


def check():
    raw = sdk.pinned(HERE/"grant.json",PIN)
    g = json.loads(raw)
    plan = Path(g["plan_path"])
    key = deployment_key()
    owner.require(owner.digest(key)==AUTHORITY,"deployment key changed")
    owner.require(g["not_before"]<=time.time()<g["expires_at"],"window closed; do not extend")
    descriptor = json.loads(sdk.pinned(plan,g["plan_sha256"]))
    owner.require(descriptor["execution"]==sdk.manifest_contract(),"native code or frozen plan changed")
    owner.require(g["purpose"]=="prepare_money_book_only_v1","not a preparation grant")
    return raw,g,plan,key


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("status","prepare-book"))
    action = parser.parse_args().action
    raw,g,plan,key = check()
    root = plan.parent
    sigfile = root/"funding-grant.sig"
    print("00:29:38 to 05:29:38 Asia/Shanghai, 2026-12-09; slot/unit/batch USD 18.56/92.77/185.53")
    print("Preparation only. Meter basis USD 1.75/14.00 per million in/out, not a settled provider tariff.")
    print(f"Grant SHA-256: {PIN}\nPlan: {plan}\nDispatch: disabled",flush=True)
    def verified(signature):
        return owner.OwnerSetup(plan,raw,signature,authority_key=key,grant_sha256=PIN)
    if action=="status":
        if os.path.lexists(sigfile):
            verified(owner.receipt.read(sigfile))
            print("PREPARATION_GRANT_SIGNATURE_VERIFIED")
        else:
            print("AWAITING_OPERATOR_SIGNATURE")
        return
    owner.require(sys.stdin.isatty() and sys.stderr.isatty() and os.geteuid()!=0,"owner terminal required")
    owner.require(set(f.name for f in root.iterdir()) <= {plan.name,sigfile.name},
                  "not a fresh preparation directory; do not reset or resume")
    if os.path.lexists(sigfile):
        setup = verified(owner.receipt.read(sigfile))
    else:
        if input("Type PREPARE to sign this local book grant only: ").strip()!="PREPARE":
            raise SystemExit("Cancelled; no signature or book created.")
        with tempfile.NamedTemporaryFile() as message:
            message.write(owner.GRANT_DOMAIN+raw)
            message.flush()
            signature = subprocess.run(["/opt/anaconda3/bin/openssl","pkeyutl","-sign","-rawin",
                "-inkey",str(VAULT/"authority"/PRIVATE),"-in",message.name],
                check=True,stdout=subprocess.PIPE).stdout
        setup = verified(signature)
        owner.new_file(sigfile,signature)
        owner.sync_dir(root)
    trust = setup.provision()
    print("BOOK_PREPARED_ONLY policy_sha256="+trust.policy_sha256)


if __name__=="__main__":
    main()
