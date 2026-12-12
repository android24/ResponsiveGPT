from copy import deepcopy
from dataclasses import replace

import pytest

from scripts import check_g6_dev05_matched_entry as audit


@pytest.fixture
def material():
    return (list(audit.native.inputs()),audit.review.sealed_units(),
            *(audit.review.load(*audit.review.INPUTS[k]) for k in ("design","fairness")))


def test_public_review_cannot_promote_completed_fixture_slots():
    result=audit.report()
    rows=result["rows"]
    assert len(rows)==10 and all(r["ordinary_entry"]=="REFUSED" for r in rows)
    assert [r["position"] for r in rows if r["prior_fixture"]=="disclosed_full_900"]==[5]
    for start in (0,5):
        group=rows[start:start+5]
        assert len({r["policy"] for r in group})==5
        assert len({r["matched_settings_sha256"] for r in group})==1
        assert len({r["expected_target_fingerprint"] for r in group})==1
    assert result["research_target_runtime_binding"]=="NOT_VERIFIED" and not result["observed_research_pairs"]
    assert result["prior_disclosed_goal_matches"]==[]


@pytest.mark.parametrize("fault",["missing","reorder","cross_unit_context","extra_evaluator_input","alias","method",
                                  "window","queries","freeze","budget","scorer","duplicate_goal"])
def test_misbound_public_inputs_refused(material,fault):
    catalog,units,design,fairness=deepcopy(material)
    spec,binding,slot=catalog[1]
    if fault=="missing": catalog.pop()
    if fault=="reorder": catalog.reverse()
    if fault=="cross_unit_context": slot["evaluation_initial"]=catalog[6][2]["evaluation_initial"]
    if fault=="extra_evaluator_input": slot["public_execution"]["targets"]={"disclosed_test":{}}
    if fault=="alias": slot["public_execution"]["users"]=["different_local_user"]
    if fault=="method": spec["policy"]="foreign"
    if fault=="window": design["observation"]["windows_s_half_open"]=[[3,12]]
    if fault=="queries": fairness["common"]["query_indices_per_episode"]=[0,12,24,37]
    if fault=="freeze": design["observation"]["frozen"]=[599,900]
    if fault=="budget": slot["public_execution"]["run_limits"]["max_attempts"]+=1
    if fault=="scorer": spec["scorer"]="different_scorer"
    if fault=="duplicate_goal":
        first,second=units.values()
        units[second[1].unit]=(second[0],replace(second[1],target_fingerprint=first[1].target_fingerprint))
    with pytest.raises((ValueError,PermissionError,TypeError)):
        audit.public_contract(catalog,units,design,fairness)


@pytest.mark.parametrize("fault",[None,"unit","user","coordinate","extra","nan","bool"])
def test_owner_projection_uses_content_not_just_names(fault):
    values=dict(following_margin_s=1.9,comfort_jerk_mps3=1.0,progress_speed_mps=23.0)
    expected=audit.target_fingerprint(values)
    targets={"disclosed_subject":values}
    unit="demo" if fault!="unit" else "another"
    user="disclosed_subject" if fault!="user" else "another"
    if fault=="coordinate": values["progress_speed_mps"]=22.
    if fault=="extra": targets["other"]={**values}
    if fault=="nan": values["progress_speed_mps"]=float("nan")
    if fault=="bool": values["comfort_jerk_mps3"]=True
    if fault is None:
        assert audit.evaluator_identity("demo",expected,unit=unit,user=user,targets=targets)==audit.content_hash(
            dict(targets=targets,program="P1"))
    else:
        with pytest.raises(ValueError):
            audit.evaluator_identity("demo",expected,unit=unit,user=user,targets=targets)
