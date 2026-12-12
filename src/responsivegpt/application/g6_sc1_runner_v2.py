"""Opt-in offline SC1: keep the private run journal out of semantic cache keys."""
from pathlib import Path

from . import g6_sc1_runner as v1
from ..domain.preference_state import content_hash
from ..infrastructure.atomic_io import atomic_json

VERSION = "offline_sc1_runner_v2"


def method_namespace(arm, coordinate):
    if arm not in ("A", "B", "C") or coordinate not in (v1.HEADWAY, v1.SPEED):
        raise ValueError("invalid public SC1 method")
    return dict(version=VERSION, arm=arm, coordinate=coordinate, r4=v1.r4.METHOD, cw1=v1.CW1_HASH,
                adapter=v1.r4.digest(Path(v1.__file__).with_name("g6_sc1.py")),
                base_wiring=v1.r4.digest(Path(v1.__file__)), wiring=v1.r4.digest(Path(__file__)))


class SC1StudyV2(v1.SC1Study):
    def __init__(self, root, config, targets, *, compensation_arm, coordinate, evaluation_initial, resume=False):
        super().__init__(root, config, targets, compensation_arm=compensation_arm, coordinate=coordinate,
                         evaluation_initial=evaluation_initial, resume=resume)
        try:
            # No decision has run. Preserve the inherited owner/feedback binding and each
            # root's private_cache; replace only its semantic namespace before frame zero.
            method = method_namespace(compensation_arm, coordinate)
            key = content_hash(method)
            self.session.reactive.cache_namespace["sc1_study"] = key
            atomic_json(self.root/"sc1-cache-v2.json", dict(method=method, semantic_key=key,
                        run_id=self.owned.run_id, owner_binding_sha256=v1.r4.digest(self.root/"sc1-binding.json")))
        except BaseException:
            self.close()
            raise
