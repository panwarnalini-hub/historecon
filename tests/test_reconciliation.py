from datetime import datetime, timedelta, timezone
import json
import pytest
from historecon import Finding, reconcile_incidents

START = datetime(2025, 1, 1, tzinfo=timezone.utc)

def finding(fid, start, end, tag="A", mode="RUN"):
    return Finding("POSSIBLE_FROZEN_SIGNAL", "medium", (tag,),
                   START + timedelta(minutes=start), START + timedelta(minutes=end),
                   {"operating_mode_key": mode}, "moderate", "ENGINEER", "Investigate", fid)

def run(fs, previous=None, run_id="1", complete=True, **kwargs):
    return reconcile_incidents(fs, previous, run_id=run_id, namespace="demo",
                               policy_version="1", complete=complete, **kwargs)

def test_extension_and_late_data_preserve_identity():
    a = run([finding("a", 2, 5)])
    b = run([finding("b", 1, 8)], json.loads(json.dumps(a)), "2")
    assert len(b["incidents"]) == 1
    assert b["incidents"][0]["incident_id"] == a["incidents"][0]["incident_id"]
    assert b["incidents"][0]["supporting_finding_ids"] == ["a", "b"]
    assert len(a["incidents"][0]["supporting_finding_ids"]) == 1
    assert b["incidents"][0]["first_observed"] == (START+timedelta(minutes=1)).isoformat()

def test_replay_and_conflicting_run_id():
    fs = [finding("a", 0, 4)]
    a = run(fs)
    assert run(fs, a) == a
    with pytest.raises(ValueError, match="reused"):
        run([], a)

def test_incomplete_and_absent_never_close():
    a = run([finding("a", 0, 4)])
    assert run([], a, "2", complete=False) == a
    b = run([], a, "2")
    assert b["incidents"] == a["incidents"]

def test_disjoint_or_different_context_stay_separate():
    a = run([finding("a", 0, 4)])
    b = run([finding("b", 5, 9), finding("c", 1, 3, mode="STOP")], a, "2")
    assert len(b["incidents"]) == 3

def test_ambiguous_split_requires_review():
    a = run([finding("a", 0, 10)])
    b = run([finding("b", 0, 3), finding("c", 7, 10)], a, "2")
    assert b["incidents"] == a["incidents"]
    assert len(b["review_required"]) == 2

def test_ambiguous_merge_requires_review():
    a = run([finding("a", 0, 3), finding("b", 7, 10)])
    b = run([finding("c", 0, 10)], a, "2")
    assert b["incidents"] == a["incidents"]
    assert len(b["review_required"][0]["candidate_incident_ids"]) == 2
