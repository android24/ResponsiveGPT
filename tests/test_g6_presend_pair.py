import json
import shutil
import socket
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from responsivegpt.application import g6_cloud_contract as c, g6_cloud_runtime as runtime
from responsivegpt.application import g6_presend_pair as pair, g6_r4_unstarted as supplement
from responsivegpt.application import g6_transport_observer
from responsivegpt.interface import g6_cloud_development as cli
from scripts.g6_presend_transport import PreSendCandidateModel


class PairTests(TestCase):
    fresh=False

    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name).resolve()
        (root/"docs/plans").mkdir(parents=True)
        known={pair.second.DEST,pair.second.DISPATCH_DEST,supplement.DEST,pair.OFFLINE}
        if self.fresh:
            known.add(pair.DEST)
        for member in known:
            folder=root/member.parent
            folder.mkdir()
            for f in (c.ROOT/member.parent).iterdir():
                (folder/f.name).symlink_to(f)
        for rel in ("src","scripts","runs","docs/verification",pair.DESIGN.parent,
                    "docs/plans/20261108_g6_holdout_pool_v1",Path(pair.fixture.POLICY).parent):
            (root/rel).symlink_to(c.ROOT/rel)
        if self.fresh:
            (root/pair.FRESH_DESIGN.parent).symlink_to(c.ROOT/pair.FRESH_DESIGN.parent)
        for target,key,value in ((c,"ROOT",root),(cli,"ROOT",root)):
            self.enterContext(patch.object(target,key,value))
        # PEP 669 watches the original resolver's code object for the process lifetime.
        g6_transport_observer._install()
        def deny(*args,**kwargs): raise AssertionError("unexpected external access")
        for target,key in ((socket,"getaddrinfo"),(socket.socket,"connect"),(c,"load_private_env")):
            self.enterContext(patch.object(target,key,deny))
        self.report=pair.prepare(root,fresh=self.fresh)
        self.path=root/(pair.FRESH_DEST if self.fresh else pair.DEST)
        self.plan=c.validate_plan(self.path)

    def test_frozen_schedule_and_fresh_denominator(self):
        src,slots,split,index,targets=pair.inputs(c.ROOT,fresh=self.fresh)
        self.assertEqual([s["arm"] for s in slots],["full","fixed_profile"])
        self.assertEqual(split["independent_units"],1)
        self.assertIsNone(split["formal_N"])
        u,=split["units"]
        self.assertNotIn(u["target_fingerprint"],index["target_fingerprints"]+index["holdout_target_fingerprints"])
        self.assertFalse(set(u["context_fingerprints"]) & set(index["context_fingerprints"]+index["holdout_context_fingerprints"]))
        self.assertEqual(self.report["admission"]["conditional_upper_usd"],"37.11")
        for key in ("slots","budgets","presend","binding","admission"):
            plan=deepcopy(self.plan)
            if key=="slots": plan[key].reverse()
            else: plan[key].clear()
            with self.subTest(key=key),self.assertRaises(PermissionError):
                pair.validate(c.ROOT,self.path,plan,split,index,targets)
        with self.assertRaises(PermissionError): pair.prepare(c.ROOT,fresh=self.fresh)

    def test_no_inherited_receipt_or_preflight(self):
        p=self.path
        auth=p.with_name("authorization.json")
        with patch.object(cli,"check_readiness",side_effect=AssertionError("gateway touched")):
            self.assertEqual(cli.main(["check","--plan",str(p)]),0)
            with self.assertRaises(PermissionError):
                cli.authorize(p,approved_sha256=pair.BASE_SHA,approval_text="test only")
            with self.assertRaises(PermissionError):
                cli.execute_batch(p,(c.ROOT/pair.second.DISPATCH_DEST).with_name("authorization.json"))
            for action in (lambda:cli.execute_batch(p,auth),lambda:cli.main(["preflight","--plan",str(p)])):
                with self.assertRaises(FileNotFoundError): action()
        self.assertFalse(auth.exists())
        self.assertFalse(p.with_name("batch-started.json").exists())
        self.assertFalse(p.with_name("runs").exists())

    def test_both_roles_use_real_adapter_without_sending(self):
        p=self.path
        cli.authorize(p,approved_sha256=c.sha(p),approval_text="isolated test root only")
        for s in self.plan["slots"]:
            cfg=cli.slot_config(p,p.with_name("authorization.json"),s["slot_id"])
            dest=p.parent/"runs"/s["slot_id"]
            dest.mkdir(parents=True)
            (dest/"run_identity.json").touch()
            with patch.object(runtime,"settings_for",return_value=({},dict(api_key="synthetic-only",base_url=c.G6_BASE_URL))):
                for role in ("fast","slow"):
                    model,_,_,ledger,_=runtime.model_components(dest,"test","test",cfg,role=role)
                    try:
                        self.assertIsInstance(model,PreSendCandidateModel)
                        self.assertTrue(ledger.fault.r4_dispatch_budget)
                        self.assertEqual(ledger.rows(),[])
                    finally:
                        model.client.close()
                        ledger.close()
                token=pair.fixture.fixture_context.set((p,None))
                try:
                    with self.assertRaisesRegex(PermissionError,"fixture peer"):
                        runtime.model_components(dest,"test","test",cfg,role="slow")
                finally:
                    pair.fixture.fixture_context.reset(token)


class FreshPairTests(PairTests):
    fresh=True

    def test_previous_exposure_is_excluded_and_arms_match_templates(self):
        src,slots,split,index,targets=pair.inputs(c.ROOT,fresh=True)
        previous=(c.ROOT/pair.DEST).parent
        old=json.loads((previous/src["split"]).read_bytes())["units"][0]
        baseline=json.loads((previous/src["exposure_index"]).read_bytes())
        self.assertEqual(set(index["target_fingerprints"]),set(baseline["target_fingerprints"])|{old["target_fingerprint"]})
        self.assertEqual(set(index["context_fingerprints"]),set(baseline["context_fingerprints"])|set(old["context_fingerprints"]))
        for key in ("holdout_target_fingerprints","holdout_context_fingerprints"):
            self.assertEqual(baseline[key],index[key])
        self.assertEqual(split["units"][0]["unit_id"],pair.FRESH_UNIT)
        self.assertEqual(set(targets["targets_by_unit"]),{pair.FRESH_UNIT})
        for s,prior in zip(slots,src["slots"],strict=True):
            expected=deepcopy(prior)
            for key in ("slot_id","unit_id","evaluation_initial"):
                expected[key]=s[key]
            for key in ("initial","users"):
                expected["public_execution"][key]=s["public_execution"][key]
            self.assertEqual(s,expected)
        self.assertEqual(self.plan["admission"]["protocol_sha256"],pair.FRESH_DESIGN_SHA)
        self.assertNotEqual(c.sha(self.path),c.sha(c.ROOT/pair.DEST))
        with self.assertRaises(PermissionError):
            cli.execute_batch(self.path,previous/"authorization.json")
        with self.assertRaises(PermissionError):
            pair.validate(c.ROOT,c.ROOT/pair.DEST,self.plan,split,index,targets)

    def test_overlap_or_new_disclosed_plan_cannot_silently_redraw(self):
        with patch("scripts.prepare_g6_holdout.generate_units",return_value=([],1)), \
                self.assertRaisesRegex(PermissionError,"no replacement"):
            pair.inputs(c.ROOT,fresh=True)
        # Remove only our scratch draft from the census, so the extra file is the sole discrepancy.
        self.path.rename(self.path.with_suffix(".checked"))
        tmp=self.path.parent.with_name("unreviewed")
        tmp.mkdir()
        (tmp/"development-plan.json").touch()
        with self.assertRaisesRegex(PermissionError,"exposure"):
            pair.prepare(c.ROOT,fresh=True)


class EvidenceTests(TestCase):
    def test_sealed_trace_acceptance_and_tamper(self):
        for arm in pair.ARMS:
            with self.subTest(arm=arm), TemporaryDirectory() as temp:
                dest=Path(temp)
                src=(c.ROOT/pair.OFFLINE).parent/"runs"/(pair.fixture.PREFIX+arm)
                for f in src.iterdir():
                    if f.name.startswith(("requests.sqlite","g6-connection","g6-presend-dials")):
                        shutil.copy2(f,dest/f.name)
                summary=json.loads((src/"summary.json").read_bytes())
                score=json.loads((src/"offline-frozen-score.json").read_bytes())
                cost=cli.ledger_cost(dest/"requests.sqlite",embedding_model="fixture-embed")
                def review(): return pair.slot_acceptance(dest,summary,score,cost)
                self.assertTrue(review()["technical_pass"])
                log=dest/"g6-presend-dials.jsonl"
                rows=[json.loads(line) for line in log.read_text().splitlines()]
                rows=[dict(r,dial=min(1,r["dial"])) for r in rows if r["event"]!="tcp_timeout_before_stream"
                      and (r["dial"],r["event"])!=(2,"dial_started")]
                log.write_text("".join(json.dumps(r)+"\n" for r in rows))
                self.assertTrue(review()["technical_pass"])  # Healthy first connection is sufficient.
                self.assertEqual(review()["recovered_connections"],0)
                cost["unknown_usage_requests"]=1
                self.assertFalse(review()["technical_pass"])
                cost["unknown_usage_requests"]=0
                score["integrity_errors"]=["test"]
                self.assertFalse(review()["technical_pass"])
                score["integrity_errors"]=[]
                with log.open("a") as f: f.write(json.dumps(rows[-1])+"\n")
                self.assertFalse(review()["checks"]["pre_send"])
                (dest/"g6-connection-slow.jsonl").unlink()
                self.assertFalse(review()["checks"]["slow"])
