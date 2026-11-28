"""Exclusive local run creation, identity checks and single-writer ownership."""

import fcntl
import json
import os
from pathlib import Path
import uuid
from .call_identity import semantic_hash


class RunDirectory:
    def __init__(self, path, *, mode="create", identity=None):
        if mode not in {"create", "resume"}:
            raise ValueError("Run mode must be create or resume")
        self.path = Path(path)
        self._lock = None
        supplied = {} if identity is None else identity
        identity_hash = semantic_hash(supplied)
        self.identity_hash=identity_hash
        marker = self.path / "run_identity.json"
        if mode == "resume":
            if not marker.is_file():
                raise ValueError(
                    "Run identity missing; preserve evidence for reconciliation"
                )
            saved = json.loads(marker.read_text())
            if saved.get("identity_hash") != identity_hash or saved.get(
                "identity_hash"
            ) != semantic_hash(saved.get("identity")):
                raise ValueError("Run identity mismatch; no files modified")
        else:
            self.path.mkdir(parents=True, exist_ok=True)
            # Matrix owns .job.lock externally; it is not run evidence.
            if any(p.name != ".job.lock" for p in self.path.iterdir()):
                raise FileExistsError("Existing run directory requires explicit resume")
        lock = open(self.path / ".run.lock", "a+")
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._lock = lock
            if mode == "create":
                saved = {
                    "version": "run_identity_v1",
                    "run_id": uuid.uuid4().hex,
                    "identity": supplied,
                    "identity_hash": identity_hash,
                }
                with marker.open("x") as out:
                    json.dump(saved, out, ensure_ascii=False, indent=2, allow_nan=False)
                    out.flush()
                    os.fsync(out.fileno())
            self.run_id = saved["run_id"]
        except BlockingIOError:
            lock.close()
            raise RuntimeError("Run already has an active writer") from None
        except BaseException:
            lock.close()
            self._lock = None
            raise

    def close(self):
        if getattr(self, "_lock", None) is not None:
            self._lock.close()
            self._lock = None

    def __del__(self):
        self.close()
