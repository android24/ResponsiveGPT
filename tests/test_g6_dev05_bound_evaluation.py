from copy import deepcopy
import shutil

import pytest

from scripts import g6_dev05_bound_evaluation as bound
from tests.test_g6_dev05_evaluator_owner import batch, issue, kit, staged, template


@pytest.mark.parametrize("fault",[None,"foreign_run","target","closed","changed_claim","replaced_database"])
def test_original_objects_once_or_fail_closed(kit,batch,monkeypatch,fault):
    setup,_,a = kit
    sid = next(iter(setup.roster))
    with staged(kit,sid) as (run,cfg,goal,runner):
        receipt = issue(batch,a,run,cfg,goal)
        original = runner._open_evaluation
        created = []
        def record(*args):
            created.append(original(*args))
            return created[-1]
        monkeypatch.setattr(runner,"_open_evaluation",staticmethod(record))
        handoff = bound.OpenedEvaluation(run,None,cfg,goal,receipt,setup.slots[sid])
        assert len(created)==1
        receiving = run
        if fault=="target":
            goal=deepcopy(goal);goal[cfg["users"][0]]["progress_speed_mps"]+=1
        if fault=="foreign_run": receiving=object()
        if fault=="closed": run.close()
        if fault=="changed_claim": (run.path/bound.ev.CLAIM).write_bytes(b"{}")
        if fault=="replaced_database":
            db=created[0][1].path
            tmp=db.with_name("same-bytes.db");shutil.copyfile(db,tmp);tmp.replace(db)
        if fault is None:
            evaluator,scores=handoff.take(receiving,None,cfg,goal)
            assert evaluator is created[0][0] and scores is created[0][1]
            with pytest.raises(PermissionError,match="reused"):
                handoff.take(receiving,None,cfg,goal)
        else:
            with pytest.raises(PermissionError,match="handoff"):
                handoff.take(receiving,None,cfg,goal)
            assert not (run.path/bound.TRANSFER).exists()
        assert len(created)==1
