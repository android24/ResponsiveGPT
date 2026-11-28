"""Candidate-specific construction over the sealed legacy cloud runner and its real worker."""
from pathlib import Path

from . import g6_window_candidate as candidate
from .g6_cloud_runner import CloudDevelopmentRunner
from ..infrastructure.atomic_io import atomic_json


class WindowCloudDevelopmentRunner(CloudDevelopmentRunner):
    def __init__(self, root, config, targets, **kwargs):
        declared = config['g6_binding'].get('study_method')
        if declared != candidate.method_contract():
            raise PermissionError('R4 entry requires the explicitly bound candidate study')
        token = candidate.opening_slot.set((Path(root).resolve(), config['g6_binding']['plan_sha256']))
        try:
            super().__init__(root, config, targets, **kwargs)
        finally:
            candidate.opening_slot.reset(token)
        try:
            self.entry = dict(schema='g6_r4_cloud_entry_v1', run_id=self.owned.run_id,
                              execution_identity=self.owned.identity_hash, plan_sha256=config['g6_binding']['plan_sha256'],
                              study_sha256=self.study_sha256, comparison=declared,
                              effective_method=candidate.METHOD if self.arm=='full' else self.arm)
            if self.arm=='full':
                candidate.install(self)
            atomic_json(self.root/'candidate-entry.json',self.entry)
        except BaseException:
            self.close()
            raise

    def summary(self,status):
        result=super().summary(status)
        result['candidate_entry']=self.entry
        if self.arm=='full':
            result['candidate_evidence']=candidate.save_receipts(self)
        return result
