"""Fresh, offline CW1 + personal SC1. Intervene only on an actual persistent write."""
from contextlib import contextmanager
from copy import copy
from pathlib import Path
import sqlite3

from .g6_sc1 import SPEED
from .g6_sc1_runner_v2 import SC1StudyV2
from .g6_window_candidate import digest
from .preference_committer import PreferenceCommitter, audit
from ..domain.preference_state import canonical, content_hash
from ..infrastructure.atomic_io import atomic_json

VERSION = "g6_persistent_write_contrast_v1"
BLOCK_REASON = "persistent_write_disabled_by_contrast"


class _BlockedReceipt(Exception):
    """Return a receipt only after the enclosing native transaction commits."""


def bind_permission(writer, permission, *, active):
    if permission not in ("allow", "block"):
        raise ValueError("unknown persistent write permission")
    native = writer.commit
    if native.__func__ is not PreferenceCommitter.commit or writer.token is None:
        raise PermissionError("requires the native adaptation commit path")

    def commit(user, proposal, *, now_s, expected_snapshot=None):
        if not active():
            raise PermissionError("persistent contrast writer is no longer active")
        if permission == "allow":
            return native(user, proposal, now_s=now_s, expected_snapshot=expected_snapshot)

        @contextmanager
        def restricted_transaction():
            with writer._write() as db:
                # A connection-local trigger sees only a real profile UPDATE, after
                # native validation and clamping. Intent-version writes are untouched.
                db.execute("""CREATE TEMP TRIGGER g6_block_profile BEFORE UPDATE OF
                    version,body,content_hash ON main.profiles
                    BEGIN SELECT RAISE(ABORT,'g6_block_profile'); END""")
                try:
                    yield db
                    return
                except sqlite3.IntegrityError as exc:
                    if str(exc) != "g6_block_profile" or exc.sqlite_errorname != "SQLITE_CONSTRAINT_TRIGGER":
                        raise
                state = writer.store.load(user, db)
                ids = proposal["feedback_ids"]
                result = dict(status="would_write", reason=BLOCK_REASON, persistent_changed=False,
                              scope="persistent", profile_version=state.version, feedback_ids=ids)
                for fid in ids:
                    changed = db.execute("""UPDATE feedback SET status='would_write',reason=?,consumed_version=?
                        WHERE user_id=? AND feedback_id=? AND status='pending'""",
                        (BLOCK_REASON, state.version, user, fid)).rowcount
                    if changed != 1:
                        raise RuntimeError("blocked write lost its pending evidence")
                writer.fault("after_feedback")
                audit(db, user, "persistent_would_write", dict(proposal=proposal, result=result,
                      source_time_s=now_s, effective_profile_hash=state.content_hash))
                db.execute("INSERT INTO proposals VALUES (?,?,?,?)",
                           (user, proposal["proposal_id"], content_hash(proposal), canonical(result)))
                writer.fault("after_audit")
                writer.fault("before_commit")
            writer.fault("after_commit")
            raise _BlockedReceipt(result)

        # The view borrows the same writer, CW1 gate and store; only this invocation's
        # write transaction changes. No duplicate validation or tentative profile exists.
        view = copy(writer)
        view._write = restricted_transaction
        try:
            return native.__func__(view, user, proposal, now_s=now_s, expected_snapshot=expected_snapshot)
        except _BlockedReceipt as receipt:
            return receipt.args[0]
    writer.commit = commit


class PersistentWriteStudy(SC1StudyV2):
    def __init__(self, root, config, targets, *, permission, evaluation_initial, resume=False):
        if permission not in ("allow", "block") or resume:
            raise PermissionError("fresh allow/block contrast required")
        super().__init__(root, config, targets, compensation_arm="B", coordinate=SPEED,
                         evaluation_initial=evaluation_initial)
        try:
            writer = self.session.committer
            bind_permission(writer, permission, active=lambda: self.session.committer is writer
                            and writer.token is not None and self.phase == "adaptation")
            # Private ownership differs by arm; the treatment is not an input to
            # the model, feedback, controller or shared semantic cache namespace.
            atomic_json(self.root / "persistent-permission.json", dict(version=VERSION, permission=permission,
                        run_id=self.owned.run_id, identity_hash=self.owned.identity_hash,
                        source_sha256=digest(Path(__file__)), base_sha256=digest(self.root / "sc1-cache-v2.json")))
        except BaseException:
            self.close()
            raise
