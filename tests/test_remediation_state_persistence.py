import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import os
import shutil
import subprocess
import sys

from responsivegpt.infrastructure.profile_repo import (
    JsonProfileRepository,
    default_profile,
)


class AtomicProfileTests(unittest.TestCase):
    def test_real_process_exit_at_write_and_replace_boundaries_is_old_or_new(self):
        for stage in (
            "before_write",
            "during_write",
            "before_replace",
            "after_replace",
        ):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                path = root / "profile.json"
                path.write_text('{"global":{"risk_sensitivity":0.2}}')
                result = subprocess.run(
                    [
                        sys.executable,
                        "tests/remediation_fault_worker.py",
                        tmp,
                        "atomic_" + stage,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(81, result.returncode, result.stderr)
                value = JsonProfileRepository(str(path)).load()["global"][
                    "risk_sensitivity"
                ]
                self.assertEqual(0.8 if stage == "after_replace" else 0.2, value)
                evidence = os.environ.get("RESPONSIVEGPT_TEST_EVIDENCE")
                if evidence:
                    shutil.copytree(root, Path(evidence) / ("atomic_" + stage))

    def test_explicit_migration_preserves_source_and_refuses_unsupported_schema(self):
        from responsivegpt.infrastructure.profile_repo import migrate_profile_json

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "old.json"
            source.write_text(json.dumps(default_profile()))
            before = source.read_bytes()
            migrate_profile_json(source, root / "new.json")
            self.assertEqual(before, source.read_bytes())
            with self.assertRaises(FileExistsError):
                migrate_profile_json(source, source)
            source.write_text('{"profile_schema_version":"future"}')
            with self.assertRaises(ValueError):
                migrate_profile_json(source, root / "unsupported.json")

    def test_unserializable_or_nonfinite_profile_does_not_truncate_valid_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile.json"
            path.write_text(json.dumps(default_profile()))
            repo = JsonProfileRepository(str(path))
            before = path.read_bytes()
            for invalid in (
                {"global": {"risk_sensitivity": object()}},
                {"global": {"risk_sensitivity": float("nan")}},
            ):
                with self.subTest(invalid=str(invalid)), self.assertRaises(
                    (TypeError, ValueError)
                ):
                    repo.save(invalid)
                self.assertEqual(before, path.read_bytes())

    def test_corrupt_existing_profile_is_never_replaced_with_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile.json"
            path.write_text("[]")
            with self.assertRaises(ValueError):
                JsonProfileRepository(str(path)).load()

    def test_atomic_replace_failure_keeps_old_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile.json"
            path.write_text(json.dumps(default_profile()))
            repo = JsonProfileRepository(str(path))
            before = path.read_bytes()
            with patch(
                "os.replace", side_effect=OSError("injected disk failure")
            ), self.assertRaises(OSError):
                repo.save({"global": {"risk_sensitivity": 0.8}})
            self.assertEqual(before, path.read_bytes())


class TransactionalPreferenceTests(unittest.TestCase):
    def test_read_snapshot_remains_consistent_while_another_connection_commits(self):
        import threading
        from tests.preference_fixture import create,target,event
        with tempfile.TemporaryDirectory() as tmp:
            store,w=create(tmp);target(w);w.ingest('A',event(),now_s=3.2)
            proposal=w.prepare('A',['f0'],now_s=4,proposal_id='concurrent-read')
            started=threading.Event();results=[]
            def writer():
                started.set();results.append(w.commit('A',proposal,now_s=4))
            with store.connection() as db:
                first=store.load('A',db)
                thread=threading.Thread(target=writer);thread.start();self.assertTrue(started.wait(2))
                self.assertEqual(first.to_dict(),store.load('A',db).to_dict())
            thread.join(15);self.assertFalse(thread.is_alive())
            self.assertEqual('committed',results[0]['status']);self.assertEqual(1,store.load('A').version)

    def test_real_process_death_at_each_transaction_boundary_preserves_consumption_version(self):
        from responsivegpt.infrastructure.state_store import StateStore
        from responsivegpt.application.preference_committer import PreferenceCommitter
        from tests.preference_fixture import create,target,event,retain
        observations=[]
        for stage in ('before_update','after_profile','after_feedback','after_audit','before_commit','after_commit'):
            with self.subTest(stage=stage),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);store,w=create(tmp);target(w)
                e=event();w.ingest('A',e,now_s=3.2)
                proposal=w.prepare('A',['f0'],now_s=4,proposal_id='durable')
                (root/'proposal.json').write_text(json.dumps(proposal))
                process=subprocess.run([sys.executable,'tests/preference_fault_worker.py',tmp,stage],capture_output=True,text=True,timeout=30)
                self.assertEqual(83,process.returncode,process.stderr)
                evidence=os.environ.get('RESPONSIVEGPT_TEST_EVIDENCE')
                if evidence:shutil.copytree(root,Path(evidence)/'preference_crashes'/stage/'before_recovery')
                reopened=StateStore(store.path,run_id=store.run_id)
                expected=1 if stage=='after_commit' else 0
                self.assertEqual(expected,reopened.load('A').version)
                self.assertEqual(expected if expected else None,reopened.feedback('A','f0')['consumed_version'])
                result=PreferenceCommitter(reopened).commit('A',proposal,now_s=4)
                self.assertEqual(1,reopened.load('A').version);self.assertEqual(1,reopened.feedback('A','f0')['consumed_version'])
                self.assertEqual(2,len(reopened.records('versions','A')))
                self.assertEqual(1,len(reopened.records('proposals','A')))
                observations.append({'fault_stage':stage,'exit_code':process.returncode,'version_after_restart':expected,'resume':result})
                if evidence:shutil.copytree(root,Path(evidence)/'preference_crashes'/stage/'after_recovery')
        retain('crash_matrix.json',observations)

    def test_two_actual_processes_with_same_expected_version_only_one_commits(self):
        import time
        from tests.preference_fixture import create,target,event,retain
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);store,w=create(tmp);target(w)
            for i in range(2):
                w.ingest('A',event('f'+str(i)),now_s=3.2)
                p=w.prepare('A',['f'+str(i)],now_s=4,proposal_id='cas'+str(i))
                (root/f'cas_{i}.json').write_text(json.dumps(p))
            children=[subprocess.Popen([sys.executable,'tests/preference_fault_worker.py',tmp,'cas_'+str(i)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for i in range(2)]
            try:
                deadline=time.monotonic()+20
                while not all((root/f'cas_{i}.ready').exists() for i in range(2)):
                    if time.monotonic()>deadline:raise TimeoutError('Writer barrier failed')
                    time.sleep(.02)
                (root/'start').write_text('both writers have the same source version')
                for child in children:
                    out,err=child.communicate(timeout=30);self.assertEqual(0,child.returncode,err)
            finally:
                for child in children:
                    if child.poll() is None:child.terminate();child.wait()
            results=[json.loads((root/f'cas_{i}.result.json').read_text()) for i in range(2)]
            self.assertEqual({'committed','stale_proposal'},{r['status'] for r in results})
            self.assertEqual(1,store.load('A').version)
            self.assertEqual(1,sum(r['consumed_version'] is not None for r in store.records('feedback','A')))
            retain('cas.json',{'results':results,'state':store.load('A').to_dict(),'feedback':store.records('feedback','A')})
            evidence=os.environ.get('RESPONSIVEGPT_TEST_EVIDENCE')
            if evidence:shutil.copytree(root,Path(evidence)/'preference_cas')

    def test_explicit_legacy_import_retains_bytes_and_export_failure_cannot_refund_consumption(self):
        from tests.preference_fixture import create,target,event,apply,retain
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);store,w=create(tmp,users=())
            source=root/'legacy.json';source.write_text(json.dumps({'global':{'risk_sensitivity':.8},'longitudinal':{'preferred_time_headway':2.4},'scenario_bias':{'highD':{'risk_sensitivity':.2}}}))
            original=source.read_bytes();w.migrate_legacy(source,user_id='A')
            self.assertEqual(original,source.read_bytes());self.assertEqual(2.4,store.load('A').values['following_margin_s'])
            self.assertEqual(1.5,store.load('A').values['comfort_jerk_mps3'])
            with self.assertRaises(FileExistsError):w.migrate_legacy(source,user_id='A')
            target(w);apply(w,event())
            with patch('responsivegpt.application.preference_committer.atomic_json',side_effect=OSError('injected export failure')):
                result=w.export_json('A',root/'export.json')
            self.assertEqual('export_failed',result['status']);self.assertEqual(1,store.load('A').version)
            self.assertEqual(1,store.feedback('A','f0')['consumed_version']);self.assertEqual(original,source.read_bytes())
            retain('migration_export.json',{'source_unchanged':original==source.read_bytes(),'export':result,'state':store.load('A').to_dict(),'audits':store.records('audits','A')})

    def test_invalid_legacy_schema_or_coordinates_are_refused_without_defaulting(self):
        from tests.preference_fixture import create
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);store,w=create(tmp,users=())
            for i,bad in enumerate(([],{'profile_schema_version':'future'},{'longitudinal':{'preferred_time_headway':9}})):
                path=root/f'bad{i}.json';path.write_text(json.dumps(bad));before=path.read_bytes()
                with self.assertRaises(ValueError):w.migrate_legacy(path,user_id='A')
                with self.assertRaises(KeyError):store.load('A')
                self.assertEqual(before,path.read_bytes())
