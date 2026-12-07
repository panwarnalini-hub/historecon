from datetime import datetime,timedelta,timezone
import pytest
from historecon import Finding
from historecon.lifecycle import IncidentDecision,IncidentService,SQLiteIncidentStore,ConcurrentUpdate,apply_decision

START=datetime(2025,1,1,tzinfo=timezone.utc)
def t(n):
    return START+timedelta(minutes=n)
def finding(fid="a",end=5):
    return Finding("POSSIBLE_FROZEN_SIGNAL","medium",("A",),t(0),t(end),{},"moderate","E","Investigate",fid)
def service(tmp_path):
    return IncidentService(SQLiteIncidentStore(tmp_path/"incidents.db"),"demo","v1")
def setup(tmp_path):
    s=service(tmp_path)
    rev,state=s.ingest([finding()],run_id="1",complete=True)
    return s,state["incidents"][0]["incident_id"]
def decision(id,incident,status,at=20,refs=(),recovery=None):
    return IncidentDecision(id,incident,status,"engineer",t(at),"Reviewed evidence",refs,recovery)

def test_full_lifecycle_and_restart(tmp_path):
    s,i=setup(tmp_path)
    s.decide(decision("d1",i,"ACKNOWLEDGED"))
    s.decide(decision("d2",i,"UNDER_REVIEW"))
    s.decide(decision("d3",i,"CONFIRMED",refs=("inspection:1",)))
    rev,state=s.decide(decision("d4",i,"RECOVERED",refs=("measurement:2",),recovery=t(10)))
    assert rev==5 and state["incidents"][0]["status"]=="RECOVERED"
    assert len(state["decision_events"])==4
    assert service(tmp_path).snapshot()==(rev,state)

def test_idempotency_and_conflicting_decision_id(tmp_path):
    s,i=setup(tmp_path)
    d=decision("d1",i,"ACKNOWLEDGED")
    first=s.decide(d)
    assert s.decide(d)==first
    with pytest.raises(ValueError,match="reused"):
        s.decide(decision("d1",i,"UNDER_REVIEW"))

def test_invalid_recovery_and_transition(tmp_path):
    s,i=setup(tmp_path)
    with pytest.raises(ValueError,match="evidence"):
        decision("d",i,"CONFIRMED")
    with pytest.raises(ValueError,match="transition"):
        s.decide(decision("d",i,"RECOVERED",refs=("x",),recovery=t(10)))
    s.decide(decision("c",i,"CONFIRMED",refs=("x",)))
    with pytest.raises(ValueError,match="follow"):
        s.decide(decision("r",i,"RECOVERED",refs=("x",),recovery=t(4)))
    assert s.snapshot()[1]["incidents"][0]["status"]=="CONFIRMED"

def test_late_evidence_requires_review_not_auto_reopen(tmp_path):
    s,i=setup(tmp_path)
    s.decide(decision("c",i,"CONFIRMED",refs=("x",)))
    s.decide(decision("r",i,"RECOVERED",refs=("y",),recovery=t(10)))
    _,state=s.ingest([finding("b",12)],run_id="2",complete=True)
    assert state["incidents"][0]["status"]=="RECOVERED"
    assert state["lifecycle_review_required"][0]["reason"]=="EVIDENCE_CONFLICTS_WITH_RECOVERY"
    _,state=s.decide(decision("reopen",i,"UNDER_REVIEW",at=25))
    assert state["incidents"][0]["reopen_count"]==1
    assert "recovery_observed_at" not in state["incidents"][0]

def test_incomplete_and_empty_runs_do_not_close(tmp_path):
    s,i=setup(tmp_path)
    prior=s.snapshot()
    assert s.ingest([],run_id="2",complete=False)==prior
    _,state=s.ingest([],run_id="2",complete=True)
    assert state["incidents"][0]["status"]=="OPEN"

def test_compare_and_swap_and_pure_transition(tmp_path):
    s,i=setup(tmp_path)
    rev,state=s.snapshot()
    updated=apply_decision(state,decision("d",i,"ACKNOWLEDGED"))
    assert state["incidents"][0]["status"]=="OPEN"
    s.store.save(s.scope,rev,updated)
    with pytest.raises(ConcurrentUpdate):
        s.store.save(s.scope,rev,state)

def test_backdated_decision(tmp_path):
    s,i=setup(tmp_path)
    s.decide(decision("d1",i,"ACKNOWLEDGED",at=30))
    with pytest.raises(ValueError,match="Backdated"):
        s.decide(decision("d2",i,"UNDER_REVIEW",at=25))


def test_incident_telemetry_separates_mutation_outcomes(tmp_path, monkeypatch):
    from historecon.observability import WorkerMetrics

    collector = WorkerMetrics()
    store = SQLiteIncidentStore(tmp_path / "metrics.db")
    s = IncidentService(store, "private-namespace", "v1", metrics=collector)
    s.ingest([], run_id="private-run", complete=False)
    _, state = s.ingest([finding()], run_id="private-run", complete=True)
    incident_id = state["incidents"][0]["incident_id"]
    d = decision("private-decision", incident_id, "ACKNOWLEDGED")
    s.decide(d)
    s.decide(d)
    with pytest.raises(ValueError):
        s.decide(decision("bad", incident_id, "ACKNOWLEDGED"))

    def concurrent(*args):
        raise ConcurrentUpdate("private-conflict")

    monkeypatch.setattr(store, "save", concurrent)
    with pytest.raises(ConcurrentUpdate):
        s.decide(decision("conflict", incident_id, "UNDER_REVIEW"))
    snapshot = collector.snapshot()
    assert snapshot["counters"] == {
        "incident.ingest.incomplete": 1, "incident.ingest.committed": 1,
        "incident.decide.committed": 1, "incident.decide.unchanged": 1,
        "incident.decide.error": 1, "incident.decide.conflict": 1,
    }
    assert snapshot["durations"]["incident.decide"]["count"] == 4
    assert "private" not in str(snapshot)
