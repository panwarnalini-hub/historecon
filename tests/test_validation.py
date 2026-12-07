from datetime import datetime, timedelta, timezone
import pytest
from historecon import Finding
from historecon.validation import EvaluationWindow, LabelledIncident, evaluate_incidents

BASE = datetime(2025,1,1,tzinfo=timezone.utc)
KIND = "POSSIBLE_FROZEN_SIGNAL"
def t(minutes):
    return BASE+timedelta(minutes=minutes)
def label(id,a,b,tag="A"):
    return LabelledIncident(id,KIND,(tag,),t(a),t(b))
def finding(id,a,b,tag="A"):
    return Finding(KIND,"medium",(tag,),t(a),t(b),{},"low","ENGINEER","Investigate",id)
def window(a,b,eligible=True,tag="A"):
    return EvaluationWindow(KIND,(tag,),t(a),t(b),eligible)
def evaluate(labels,findings,windows,**kwargs):
    return evaluate_incidents(labels,findings,windows,dataset_id="synthetic-test",
                              dataset_sha256="0"*64,protocol_id="fixed-v1",**kwargs)

def test_one_to_one_and_negative_window():
    r=evaluate([label("a",10,20)],[finding("x",10,20),finding("y",12,19),
                finding("z",50,60)],[window(0,30),window(40,70)])
    assert (r["metrics"]["tp"],r["metrics"]["fp"],r["metrics"]["fn"])==(1,2,0)
    assert r["metrics"]["precision"]==pytest.approx(1/3)
    assert r["metrics"]["recall"]==1
    assert r["metrics"]["false_alerts_per_diagnostic_tag_day"]==pytest.approx(48)

def test_abstentions_and_outside_are_not_false_positives():
    r=evaluate([label("a",10,20),label("b",50,60)],
               [finding("x",10,20),finding("y",50,60),finding("z",80,90)],
               [window(0,30),window(40,70,False)])
    assert r["metrics"]["recall"]==1
    assert r["metrics"]["recall_including_abstentions"]==0.5
    assert r["metrics"]["fp"]==0
    assert len(r["unscored_findings"])==2
    assert r["metrics"]["abstention_scope_time_fraction"]==0.5

def test_exact_scope_and_point_tolerance():
    r=evaluate([label("a",10,10)],[finding("x",11,11),finding("y",10,10,"B")],
               [window(0,30)],point_tolerance_seconds=60)
    assert r["metrics"]["tp"]==1
    assert r["matched_events"][0]["onset_offset_seconds"]==60
    assert len(r["unscored_findings"])==1

def test_duplicate_replay_and_order_independent_hash():
    a=label("a",10,20)
    x,y=finding("x",10,20),finding("y",22,25)
    r=evaluate([a],[x,y,x],[window(0,30)])
    s=evaluate([a],[y,x],[window(0,30)])
    assert r==s

def test_invalid_windows_labels_and_budget():
    with pytest.raises(ValueError):
        evaluate([],[],[window(0,20),window(15,30)])
    with pytest.raises(ValueError):
        evaluate([label("a",10,40)],[],[window(0,30)])
    with pytest.raises(ValueError,match="budget"):
        evaluate([label("a",10,20)],[finding("x",10,20),finding("y",12,19)],
                 [window(0,30)],max_comparisons=1)

def test_augmenting_path_maximizes_cardinality():
    r=evaluate([label("a",10,20),label("b",15,25)],
               [finding("x",10,21),finding("y",10,12)],
               [window(0,30)],minimum_iou=0.15)
    assert r["metrics"]["tp"]==2

def test_empty_negative_window_has_undefined_precision_and_recall():
    r=evaluate([],[],[window(0,30)])
    assert r["metrics"]["precision"] is None
    assert r["metrics"]["recall"] is None
    assert r["metrics"]["false_alerts_per_diagnostic_tag_day"]==0
