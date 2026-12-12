"""Local DEV-05 owner console. Run a fresh experiment with one command."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import fcntl
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import g6_dev05_batch as batch
from ..application import g6_dev05_followup as tail
from ..application import g6_native_routing as routing
from ..domain.preference_state import content_hash
from scripts import g6_dev05_issuer_setup as keys
from scripts import g6_dev05_production_handoff as production
from scripts.check_g6_dev05_native_routing_v2 import inputs
from scripts.check_g6_dev05_pilot_design import DESIGN

live, native, owner, sdk = batch.live, batch.native, batch.owner, batch.sdk
RUNS = native.ROOT/"runs"
SHANGHAI = timezone(timedelta(hours=8))
PINS = {
    "authority": "0b306b3346778a97d5a9b6b119b715a63766dcc05a4b7e9202d3cccc2c6693e8",
    "enrollment": "c03539e51dba7f1583e2cd832599f569fc3c284d7c5d1d08a01baf98d9079896",
    "evaluator": "268bfe46bef2ae7d617cb8f883814f7682d8dfd4099a498e0c9f2ea16de4d664",
}
TERMS = dict(input_rate=1750, output_rate=14000, slot_cap=18_560_000_000,
             unit_cap=92_770_000_000, batch_cap=185_530_000_000)
ENV_FIELDS = ("JIEKOU_API_KEY","G6_JIEKOU_BASE_URL","PRIMARY_MODEL",
              "OLLAMA_BASE_URL","OLLAMA_EMBED_MODEL","OLLAMA_EMBED_DIGEST")


class Refused(Exception):
    """Only operator-safe messages may cross the command boundary."""


def require(ok, message):
    if not ok:
        raise Refused(message)


@contextmanager
def configuration(path):
    # Spawned workers use the standard project loader. Never source shell code or
    # inherit unrelated settings from another checkout's configuration.
    added = []
    try:
        if path is not None:
            st = path.lstat()
            require(stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o022,
                    "unsafe environment file")
            values = native.contract.load_private_env(path,environ={})
            for k in ENV_FIELDS:
                if k in values and k not in os.environ:
                    os.environ[k] = values[k]
                    added.append(k)
        yield
    finally:
        for k in added:
            os.environ.pop(k,None)


def public_plan():
    records = list(inputs())
    catalog = live.public_catalog()
    slots = [s for _,_,s in records]
    require(len(slots) == 10 and [s["slot_id"] for s in slots] == list(catalog), "public roster mismatch")
    for _,binding,slot in records:
        require(content_hash(binding) == routing.MODEL_BINDING_SHA and
                routing.select(routing.SCOPE,slot).arm == slot["arm"] and
                owner.digest(owner.encode(slot)) == catalog[slot["slot_id"]]["public_slot_sha256"],
                "public slot or model drift")
    contract = live.contract()
    sdk.pinned(native.ROOT/DESIGN,contract["design_sha256"])
    sdk.pinned(native.ROOT/live.draw.BASE/"receipt.json",contract["draw_sha256"])
    return dict(scope=routing.SCOPE,binding=records[0][1],slots=slots,execution=contract)


def role_dir(role):
    if role == "authority":
        return keys.VAULT/"authority"
    return Path.home()/(".responsivegpt-dev05-"+role)


def selected_plan(*, first_slot=False):
    plan = public_plan()
    if not first_slot and not tail.has_source(RUNS):
        return plan
    scope = tail.FIRST if first_slot else tail.NINE
    slots = plan["slots"][scope.positions]
    scope.verify(RUNS,slots)
    return dict(plan, slots=slots, execution=live.contract(scope=scope))


def public_keys():
    result = {"authority":production.deployment_key()}
    for role in ("enrollment","evaluator"):
        result[role] = keys.public_bytes(role_dir(role)/(role+".pub"),os.getuid())
    require(len(set(result.values())) == 3 and all(owner.digest(k) == PINS[r] for r,k in result.items()),
            "registered public key mismatch")
    return result


def saved_password(role, expected):
    """Read only an explicitly provisioned, role- and public-key-specific Keychain item."""
    if sys.platform != "darwin":
        return None
    result = subprocess.run(
        ["/usr/bin/security","find-generic-password","-s","ResponsiveGPT.DEV05."+role,
         "-a",owner.digest(expected),"-w"],
        stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=30)
    if result.returncode == 44:  # errSecItemNotFound
        return None
    require(result.returncode == 0,"owner Keychain unavailable")
    return result.stdout.removesuffix(b"\n")


def unlock(role, expected, name=None, *, saved=False):
    folder = role_dir(role)
    keys.directory(folder,os.getuid(),0o077)
    filename = name or role+".encrypted.pem"
    if name is None and role != "authority" and not os.path.lexists(folder/filename):
        filename = "key.encrypted.pem"
    require(Path(filename).name == filename, "expected a filename inside the role directory")
    fd = os.open(folder/filename,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as stream:
        st = os.fstat(fd)
        require(stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077
                and st.st_nlink == 1 and 0 < st.st_size <= 8192, "unsafe signer file")
        raw = stream.read(8193)
    require(raw.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----"), "encrypted PKCS#8 signer required")
    secret = saved_password(role,expected) if saved else None
    if secret is None:
        require(sys.stdin.isatty() and sys.stderr.isatty(),"encrypted signer requires local unlock or owner Keychain")
        secret = keys.prompt(f"Unlock {role} (local, hidden): ").encode()
    signer = serialization.load_pem_private_key(raw,password=secret)
    require(isinstance(signer,Ed25519PrivateKey) and signer.public_key().public_bytes_raw() == expected,
            "signer does not match the registered public key")
    return signer


def directory(name):
    require(re.fullmatch(r"g6_dev05_[A-Za-z0-9_-]{1,80}",name), "expected a g6_dev05_ batch name under runs/")
    root = RUNS/name
    require(root == root.resolve(), "redirected batch path")
    return root


def timestamp(epoch):
    return datetime.fromtimestamp(epoch,SHANGHAI).isoformat()


def read_batch(root, plan_sha, pub, expected_release=None):
    plan = root/"development-plan.json"
    require(owner.digest(owner.receipt.read(plan)) == plan_sha, "plan no longer matches this build")
    grant = owner.receipt.read(root/"grant.json")
    release = owner.receipt.read(root/"authorization.json")
    release_sha = owner.digest(release)
    require(expected_release is None or expected_release == release_sha, "wrong release digest")
    a = batch.Anchors(plan,pub["authority"],grant,owner.receipt.read(root/"funding-grant.sig"),
                      owner.digest(grant),owner.digest(owner.receipt.read(root/owner.money.POLICY)),
                      release_sha,owner.receipt.read(root/"authorization.sig"))
    setup, _ = batch._fresh(a,pub["evaluator"])
    require(setup.key == pub["enrollment"], "wrong enrollment key")
    return a, setup


def issue(root, plan, pub, start, *, saved=False):
    """Issue a new signed envelope. No inference and no repair of an interrupted issue."""
    require(not os.path.lexists(root), "batch already exists; no reuse")
    plan_raw = owner.encode(plan)
    digest = owner.digest(plan_raw)
    if start == "now":
        begin = int(time.time())
    else:
        dt = datetime.fromisoformat(start)
        require(dt.utcoffset() == timedelta(hours=8) and not dt.microsecond, "expected ISO time with +08:00")
        begin = int(dt.timestamp())
    scope = tail.scope_for(plan)
    limits = plan["execution"]["limits"]
    terms = dict(TERMS,batch_cap=scope.cap,unit_cap=min(TERMS["unit_cap"],scope.cap)) if scope else TERMS
    end = begin + limits["seconds"]
    require(begin <= time.time() < end, "window not active")
    print(f"{root.name} | {timestamp(begin)} to {timestamp(end)} | plan {digest}\n"
          f"{limits['slots']} serial gpt-5.2 slots, max {limits['attempts']} attempts including local embeddings, {limits['tokens']} tokens.\n"
          f"USD 18.56/slot, {terms['unit_cap']/1e9:.2f}/unit, {terms['batch_cap']/1e9:.2f}/batch. Input/output USD 1.75/14 per million tokens.\n"
          "This is a metering cap, not guaranteed provider settlement.",file=sys.stderr,flush=True)
    signer = unlock("authority",pub["authority"],saved=saved)
    path = root/"development-plan.json"
    grant = owner.encode(dict(purpose="prepare_money_book_only_v1",plan_path=str(path),plan_sha256=digest,
        enrollment_public_key=pub["enrollment"].hex(),not_before=begin,expires_at=end,
        covered_nano_usd=terms["batch_cap"],**terms))
    current_plan = selected_plan(first_slot=scope is tail.FIRST) if scope else public_plan()
    require(begin <= time.time() < end and owner.encode(current_plan) == plan_raw,
            "window expired or plan changed before issuance")
    root.mkdir(mode=0o700,exist_ok=False)
    owner.new_file(path,plan_raw)
    owner.new_file(root/"grant.json",grant)
    signature = signer.sign(owner.GRANT_DOMAIN+grant)
    owner.new_file(root/"funding-grant.sig",signature)
    owner.sync_dir(root)
    setup = owner.OwnerSetup(path,grant,signature,authority_key=pub["authority"],grant_sha256=owner.digest(grant))
    trust = setup.provision()
    release = owner.encode(dict(purpose=scope.version if scope else live.KIND,plan_sha256=digest,grant_sha256=owner.digest(grant),
        policy_sha256=trust.policy_sha256,not_before=begin,expires_at=end,evaluator_public_key=pub["evaluator"].hex()))
    setup.check_current()
    owner.new_file(root/"authorization.json",release)
    domain = scope.domain if scope else live.RELEASE_DOMAIN
    owner.new_file(root/"authorization.sig",signer.sign(domain+release))
    owner.sync_dir(root)
    return read_batch(root,digest,pub,owner.digest(release))


def host_checks(plan, probe):
    # Return only named checks, never credentials, endpoints from the environment or exception text.
    checks = {}
    def check(name, action):
        try:
            action()
        except Exception as error:
            checks[name] = type(error).__name__
        else:
            checks[name] = "PASS"
    check("power",native.require_external_power)
    check("runtime",lambda:require(sys.version_info >= (3,12) and
        (version("httpx"),version("httpcore")) == ("0.27.0","1.0.2"),"unqualified runtime"))
    check("model_binding",lambda:native.contract.bound_settings(plan["binding"]))
    if checks["model_binding"] == "ValueError":
        checks["model_binding"] = "INCOMPLETE_CONFIG"
    if probe:
        if checks["model_binding"] == "PASS":
            check("embedding_inventory",lambda:native.embedding_inventory(plan["binding"],
                native.contract.bound_settings(plan["binding"])[0]))
        else:
            checks["embedding_inventory"] = "NOT_CHECKED"
        check("gateway_head",lambda:native.cloud_gateway_preflight(native.contract.G6_BASE_URL))
    return checks


def operator(args):
    require(Path.cwd() == native.ROOT,"run from the project root")
    native.gate()
    if args.action == "check":
        with configuration(args.env_file):
            return execute(args)
    # Serialize local owner commands across batch names, before scanning prior claims.
    RUNS.mkdir(exist_ok=True)
    fd = os.open(RUNS,os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Refused("another DEV-05 owner command is active") from exc
        with configuration(args.env_file):
            return execute(args)
    finally:
        os.close(fd)


def require_unused_units(plan):
    units = {slot["unit_id"] for slot in plan["slots"]}
    scope = tail.scope_for(plan)
    if scope:
        scope.verify(RUNS,plan["slots"])
    for prior in RUNS.glob("g6_dev05_*"):
        if scope and prior.name in scope.sources:
            continue
        if any(os.path.lexists(prior/name) for name in ("batch-started.json","batch-status.json")):
            history = json.loads(owner.receipt.read(prior/"development-plan.json"))
            require(units.isdisjoint(slot["unit_id"] for slot in history["slots"]),
                    "development units already started; a fresh independent plan is required")


def execute(args):
    direct = args.action == "run"
    checking = args.action == "check"
    first = getattr(args,"first_slot",False)
    if first:
        require(direct or (checking and args.batch is None),"use --first-slot without a batch name")
    plan = selected_plan(first_slot=first) if direct or (checking and args.batch in (None,tail.DEST)) else public_plan()
    digest = owner.digest(owner.encode(plan))
    scope = tail.scope_for(plan)
    name = (scope.dest if scope else "g6_dev05_"+digest[:16]) if direct else args.batch
    root = directory(name) if name else None
    if not checking:
        require(os.geteuid() != 0 and (direct or sys.stdin.isatty() and sys.stderr.isatty()),
                "local owner terminal required")
        if direct and scope and os.path.lexists(root):
            return prior_followup(root,plan)
        require_unused_units(plan)
    try:
        pub = public_keys()
    except Exception as exc:
        if not checking or root is not None:
            raise Refused("registered public keys unavailable or mismatched") from exc
        pub = None
    if args.action == "issue" or direct:
        if not direct:
            require(args.plan_sha256 == digest,"wrong public plan digest")
        require(not os.path.lexists(root),"batch already exists; no reuse")
    elif root is not None:
        a, setup = read_batch(root,digest,pub,getattr(args,"release_sha256",None))
    checks = host_checks(plan,not checking or args.probe)
    healthy = pub is not None and all(v == "PASS" for v in checks.values())
    report = dict(plan_sha256=digest,model=plan["binding"]["chat_model"],limits=plan["execution"]["limits"],
                  public_keys="MATCH" if pub else "UNVERIFIED",host=checks,started=False)
    if scope:
        report.update(source_batch=tail.SOURCE,selected_slots=[s["slot_id"] for s in plan["slots"]],
                      followup=scope.provenance(),batch_cap_nano_usd=scope.cap)
        if scope is tail.NINE:
            report["excluded_started_slots"] = 1
    if not checking:
        require(healthy,"host not ready; run check --probe")
    if direct:
        enrollment = unlock("enrollment",pub["enrollment"],saved=True)
        evaluator = unlock("evaluator",pub["evaluator"],saved=True)
        a, setup = issue(root,plan,pub,"now",saved=True)
    elif args.action == "issue":
        a, setup = issue(root,plan,pub,args.start)
    if root is not None:
        setup.check_current()
        report.update(batch=name,release_sha256=a.release_sha256,not_before=timestamp(setup.g["not_before"]),
                      expires_at=timestamp(setup.g["expires_at"]),batch_cap_nano_usd=setup.g["batch_cap"])
    if checking:
        report["status"] = ("SIGNED_BATCH_VERIFIED" if root else "PUBLIC_PLAN_ONLY") if healthy else "HOST_BLOCKED"
        return report
    if args.action == "issue":
        return dict(report,status="ISSUED_NOT_STARTED")
    if not direct:
        enrollment = unlock("enrollment",pub["enrollment"],args.enrollment_pem)
        evaluator = unlock("evaluator",pub["evaluator"],args.evaluator_pem)
    current, _ = read_batch(root,digest,pub,a.release_sha256)
    require(current == a,"batch changed while unlocking")
    result = batch.run_with_owner(a,enrollment,evaluator)
    return dict(report,status=result["status"],started=True,slots=len(result["runs"]),
                status_path=str(root/"batch-status.json"),formal_result=False)


def prior_followup(root, plan):
    """Report existing work without ever reissuing or dispatching it."""
    prior = json.loads(owner.receipt.read(root/"development-plan.json"))
    scope = tail.scope_for(plan)
    require(scope and tail.scope_for(prior) is scope and root.name == scope.dest and prior["slots"] == plan["slots"] and
            prior["execution"]["followup"] == scope.provenance(),"unrecognized existing follow-up")
    require((root/"batch-status.json").is_file(),"supplement already claimed without a final report; no replay")
    report = json.loads(owner.receipt.read(root/"batch-status.json"))
    rows = report["runs"]
    require(report.get("followup") == scope.provenance() and
            report["plan_sha256"] == owner.digest(owner.receipt.read(root/"development-plan.json")) and
            [r["slot_id"] for r in rows] == [s["slot_id"] for s in plan["slots"]],
            "foreign follow-up history")
    done = sum(r["status"]=="COMPLETED" and r.get("exit_code")==0 and
               r.get("source_frames")==900 and r.get("frozen_checks")==300 and
               r.get("technical_review",{}).get("technical_pass") is True for r in rows)
    return dict(status="ALREADY_COMPLETED" if report["status"]=="COMPLETED" and done==len(rows)
                else "EXISTING_BATCH_NOT_RESTARTED", recorded_status=report["status"], completed=done,
                failed=sum(r["status"]=="FAILED" for r in rows),
                not_started=sum(r["status"].startswith("NOT_STARTED") for r in rows),
                slots=len(rows),started=False,batch=root.name,status_path=str(root/"batch-status.json"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    actions = parser.add_subparsers(dest="action",required=True)
    run = actions.add_parser("run",allow_abbrev=False,help="Run the applicable signed roster once (ten new or nine verified untouched slots).")
    check = actions.add_parser("check",allow_abbrev=False,help="Read-only public plan and optional signed batch check.")
    check.add_argument("batch",nargs="?")
    check.add_argument("--probe",action="store_true",help="Also query local model metadata and use credential-free gateway HEAD.")
    for action in (run,check):
        action.add_argument("--first-slot",action="store_true",
                            help="Select only target 01 fixed_profile as a new post-hoc 900-frame diagnostic.")
    grant = actions.add_parser("issue",allow_abbrev=False,help="Owner only: sign one new batch, without starting it.")
    grant.add_argument("batch")
    grant.add_argument("--plan-sha256",required=True)
    grant.add_argument("--start",required=True,help="now or active Shanghai ISO timestamp (+08:00)")
    start = actions.add_parser("start",allow_abbrev=False,help="Owner only: execute a signed batch once; may incur charges.")
    start.add_argument("batch")
    start.add_argument("--release-sha256",required=True)
    for role in ("enrollment","evaluator"):
        start.add_argument("--"+role+"-pem",help="Encrypted PKCS#8 filename in the local role directory.")
    for action in (run,check,grant,start):
        action.add_argument("--env-file",type=Path,help="Use a local .env for G6 settings. Process variables take priority.")
    args = parser.parse_args(argv)
    try:
        result = operator(args)
    except (Exception,KeyboardInterrupt) as error:
        reason = str(error) if isinstance(error,Refused) else type(error).__name__
        print(json.dumps(dict(status="STOPPED",action=args.action,reason=reason)),file=sys.stderr)
        return 1
    print(json.dumps(result,indent=2))
    return 2 if result["status"] in ("HOST_BLOCKED","EXISTING_BATCH_NOT_RESTARTED") else 0


if __name__ == "__main__":
    raise SystemExit(main())
