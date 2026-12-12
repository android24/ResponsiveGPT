import json

import pytest

from scripts import prepare_g6_dev05_first_draw as prep


@pytest.fixture
def batch(tmp_path, monkeypatch):
    # Deliberately synthetic entropy; tests never touch the registered output directory.
    monkeypatch.setattr(prep.secrets, "token_hex", lambda n: "ab"*n)
    prior = {k:[] for k in ("prior_targets","prior_contexts","reserved_targets","reserved_contexts")}
    prior["public_reserved_snapshot_sha256"] = "0"*64
    return tmp_path/"new", prior


def test_commit_precedes_read_and_cannot_be_replaced(batch, monkeypatch):
    dest, before = batch
    monkeypatch.setattr(prep, "derive", lambda *a: pytest.fail("commit inspected candidates"))
    pin = prep.commit(dest, before)
    assert pin == prep.digest((dest/"commitment.json").read_bytes())
    assert not (dest/"public-inputs.json").exists()
    with pytest.raises(FileExistsError):
        prep.commit(dest, before)
    with pytest.raises(ValueError, match="seal mismatch"):
        prep.materialize(dest,"0"*64,lambda:before)
    assert not (dest/"draw-claimed.json").exists()


def test_exactly_two_and_verify_is_read_only(batch, monkeypatch):
    dest, before = batch
    pin = prep.commit(dest,before)
    result = prep.materialize(dest,pin,lambda:before)
    assert result["status"] == "PREPARED_OFFLINE_ONLY" and result["indices"] == [1,2]
    assert all(n == 0 for n in result["overlap_counts"].values())
    assert (result["cumulative_targets"],result["cumulative_contexts"]) == (2,6)
    public = json.loads((dest/"public-inputs.json").read_bytes())
    assert not public["dispatchable"] and len(public["units"]) == 2
    assert all(set(u) == {"unit","programs","adaptation_initial","evaluation_initial"} for u in public["units"])
    monkeypatch.setattr(prep.secrets,"token_hex",lambda n:pytest.fail("replay requested new entropy"))
    assert prep.verify(dest,pin) == result
    with pytest.raises(FileExistsError):
        prep.materialize(dest,pin,lambda:before)


@pytest.mark.parametrize("where",["prior_targets","prior_contexts","reserved_targets","reserved_contexts"])
def test_overlap_kept_without_replacement(batch,where):
    dest, before = batch
    records = prep.derive("ab"*32,prep.inputs(),before)["exposure-after.json"]["drawn_groups"]
    before[where] = [records[1]["target"] if where.endswith("targets") else records[0]["contexts"][2]]
    pin = prep.commit(dest,before)
    result = prep.materialize(dest,pin,lambda:before)
    assert result["status"] == "HOLD_OVERLAP_NO_REPLACEMENT"
    assert result["overlap_counts"][where] == 1 and result["redraws"] == 0
    assert prep.verify(dest,pin) == result
    with pytest.raises(FileExistsError):
        prep.materialize(dest,pin,lambda:before)


def test_exposure_change_stops_before_any_candidate(batch,monkeypatch):
    dest,before = batch
    pin = prep.commit(dest,before)
    monkeypatch.setattr(prep,"derive",lambda *a:pytest.fail("candidate generated after drift"))
    with pytest.raises(ValueError, match="exposure changed"):
        prep.materialize(dest,pin,lambda:{**before,"source_files":400})
    assert json.loads((dest/"halt.json").read_bytes())["draws"] == 0
    with pytest.raises(FileExistsError):
        prep.materialize(dest,pin,lambda:before)


@pytest.mark.parametrize("path",["owner/entropy.json","public-inputs.json","owner/hidden-targets.json",
                                  "exposure-after.json","receipt.json"])
def test_replay_detects_changed_artifacts(batch,path):
    dest,before = batch
    pin = prep.commit(dest,before)
    prep.materialize(dest,pin,lambda:before)
    (dest/path).write_text('{"seed":"'+"00"*32+'"}')
    with pytest.raises(ValueError, match="seal mismatch"):
        prep.verify(dest,pin)
