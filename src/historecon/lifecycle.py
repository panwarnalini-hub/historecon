"""Audited diagnostic incident decisions and transactional state persistence.

Separate from model-health notification alerts. No automatic recovery.
"""
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
import sqlite3
from time import perf_counter
from contextlib import closing

from .normalize import _timestamp
from .observability import _record_operation
from .reconciliation import reconcile_incidents


class ConcurrentUpdate(RuntimeError):
    """A different writer committed this scope since it was read."""


def _name(value):
    if not isinstance(value,str) or not value.strip():
        raise ValueError("Nonempty identifier required")
    return value


def _json(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False)


def _time(value):
    if isinstance(value,str):
        value=datetime.fromisoformat(value.replace("Z","+00:00"))
    if not isinstance(value,datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Timezone-aware decision timestamp required")
    return _timestamp(value)


TRANSITIONS={
    "OPEN":{"ACKNOWLEDGED","UNDER_REVIEW","CONFIRMED","DISMISSED"},
    "ACKNOWLEDGED":{"UNDER_REVIEW","CONFIRMED","DISMISSED"},
    "UNDER_REVIEW":{"CONFIRMED","DISMISSED"},
    "CONFIRMED":{"RECOVERED","UNDER_REVIEW"},
    "DISMISSED":{"UNDER_REVIEW"},
    "RECOVERED":{"UNDER_REVIEW"},
}


@dataclass(frozen=True)
class IncidentDecision:
    event_id: str
    incident_id: str
    target_status: str
    actor: str
    occurred_at: object
    reason: str
    evidence_refs: tuple = ()
    recovery_observed_at: object = None

    def __post_init__(self):
        for key in ("event_id","incident_id","actor","reason","target_status"):
            _name(getattr(self,key))
        if self.target_status not in set().union(*TRANSITIONS.values()):
            raise ValueError("Unknown target status")
        object.__setattr__(self,"occurred_at",_time(self.occurred_at).isoformat())
        if not isinstance(self.evidence_refs,(list,tuple)):
            raise TypeError("Expected evidence reference sequence")
        refs=tuple(sorted(set(_name(v) for v in self.evidence_refs)))
        object.__setattr__(self,"evidence_refs",refs)
        if self.target_status in ("CONFIRMED","DISMISSED","RECOVERED") and not refs:
            raise ValueError("Adjudication requires explicit evidence references")
        if self.target_status=="RECOVERED":
            if self.recovery_observed_at is None:
                raise ValueError("Recovery observation timestamp required")
            at=_time(self.recovery_observed_at)
            if at>_time(self.occurred_at):
                raise ValueError("Recovery cannot follow the decision timestamp")
            object.__setattr__(self,"recovery_observed_at",at.isoformat())
        elif self.recovery_observed_at is not None:
            raise ValueError("Recovery timestamp only allowed for recovery decisions")

    def payload(self):
        return {"event_id":self.event_id,"incident_id":self.incident_id,
                "target_status":self.target_status,"actor":self.actor,
                "occurred_at":self.occurred_at,"reason":self.reason,
                "evidence_refs":list(self.evidence_refs),
                "recovery_observed_at":self.recovery_observed_at}


def apply_decision(state,decision):
    """Pure state transition with idempotent event IDs and append-only audit history."""
    if not isinstance(decision,IncidentDecision):
        raise TypeError("Expected IncidentDecision")
    if not isinstance(state,dict) or state.get("schema_version")!=1:
        raise ValueError("Unsupported reconciliation state")
    result=deepcopy(state)
    events=result.setdefault("decision_events",[])
    payload=decision.payload()
    for event in events:
        if event["event_id"]==decision.event_id:
            if event["decision"]!=payload:
                raise ValueError("Decision ID reused with different content")
            return result
    matches=[i for i in result["incidents"] if i["incident_id"]==decision.incident_id]
    if len(matches)!=1:
        raise ValueError("Unknown or ambiguous incident ID")
    incident=matches[0]
    previous=incident["status"]
    if decision.target_status not in TRANSITIONS.get(previous,set()):
        raise ValueError("Invalid incident transition")
    at=_time(decision.occurred_at)
    prior=[e for e in events if e["incident_id"]==decision.incident_id]
    if prior and at<_time(prior[-1]["decision"]["occurred_at"]):
        raise ValueError("Backdated decision")
    if at<_timestamp(incident["first_observed"]):
        raise ValueError("Decision predates incident")
    if decision.target_status=="RECOVERED" and _time(decision.recovery_observed_at)<=_timestamp(incident["last_observed"]):
        raise ValueError("Recovery evidence must follow last observed finding")
    event={"event_id":decision.event_id,"incident_id":decision.incident_id,
           "previous_status":previous,"target_status":decision.target_status,"decision":payload,
           "sequence":len(events)+1}
    events.append(event)
    incident["status"]=decision.target_status
    incident["last_decision_id"]=decision.event_id
    if previous in ("DISMISSED","RECOVERED") and decision.target_status=="UNDER_REVIEW":
        incident["reopen_count"]=incident.get("reopen_count",0)+1
    # Active recovery evidence is meaningful only in the recovered state.
    if decision.target_status=="RECOVERED":
        incident["recovery_observed_at"]=decision.recovery_observed_at
    else:
        incident.pop("recovery_observed_at",None)
    return result


def reconcile_lifecycle(findings,previous=None,**kwargs):
    """Reconcile complete runs; flag contradictory evidence for explicit review."""
    result=reconcile_incidents(findings,previous,**kwargs)
    if not kwargs.get("complete",False):
        return result
    old={i["incident_id"]:i for i in (previous or {}).get("incidents",[])}
    existing=result.setdefault("lifecycle_review_required",[])
    keys={(x["incident_id"],x["run_id"],x["reason"]) for x in existing}
    for incident in result["incidents"]:
        before=old.get(incident["incident_id"])
        if before is None or before["status"] not in ("RECOVERED","DISMISSED"):
            continue
        new_ids=sorted(set(incident["supporting_finding_ids"])-set(before["supporting_finding_ids"]))
        if not new_ids:
            continue
        # Late or repeated evidence never automatically reopens a decision.
        reason="NEW_SUPPORT_FOR_CLOSED_INCIDENT"
        if before["status"]=="RECOVERED" and _timestamp(incident["last_observed"])>=_time(before["recovery_observed_at"]):
            reason="EVIDENCE_CONFLICTS_WITH_RECOVERY"
        key=(incident["incident_id"],kwargs["run_id"],reason)
        if key not in keys:
            existing.append({"incident_id":key[0],"run_id":key[1],"reason":reason,
                             "new_finding_ids":new_ids})
            keys.add(key)
    return result


class SQLiteIncidentStore:
    """Local durable compare-and-swap store; no third-party dependency.

    One transaction commits reconciliation state and its decision audit together.
    Use an approved transactional database adapter for distributed deployments.
    """
    def __init__(self,path,timeout=10):
        self.path=str(path)
        if self.path==":memory:":
            raise ValueError("A durable SQLite file path is required")
        self.timeout=timeout
        with closing(self._connect()) as conn, conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS diagnostic_incident_state (
                scope TEXT PRIMARY KEY, revision INTEGER NOT NULL,
                payload TEXT NOT NULL, checksum TEXT NOT NULL)""")

    def _connect(self):
        return sqlite3.connect(self.path,timeout=self.timeout)

    def load(self,scope):
        _name(scope)
        with closing(self._connect()) as conn:
            row=conn.execute("SELECT revision,payload,checksum FROM diagnostic_incident_state WHERE scope=?",(scope,)).fetchone()
        if row is None:
            return 0,None
        revision,payload,checksum=row
        if sha256(payload.encode()).hexdigest()!=checksum:
            raise ValueError("Incident state checksum mismatch")
        return revision,json.loads(payload)

    def save(self,scope,expected_revision,state):
        _name(scope)
        if type(expected_revision) is not int or expected_revision<0:
            raise ValueError("Invalid expected revision")
        if not isinstance(state,dict) or state.get("schema_version")!=1:
            raise ValueError("Invalid incident state")
        payload=_json(state)
        checksum=sha256(payload.encode()).hexdigest()
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row=conn.execute("SELECT revision FROM diagnostic_incident_state WHERE scope=?",(scope,)).fetchone()
            actual=row[0] if row else 0
            if actual!=expected_revision:
                raise ConcurrentUpdate("Incident state revision changed")
            next_revision=actual+1
            conn.execute("""INSERT INTO diagnostic_incident_state(scope,revision,payload,checksum)
                VALUES(?,?,?,?) ON CONFLICT(scope) DO UPDATE SET revision=excluded.revision,
                payload=excluded.payload,checksum=excluded.checksum""",
                (scope,next_revision,payload,checksum))
        return next_revision


class IncidentService:
    """Transactional orchestration over a load/save compare-and-swap store."""
    def __init__(self,store,namespace,policy_version,*,metrics=None):
        self.store=store
        self.namespace=_name(namespace)
        self.policy_version=_name(policy_version)
        self.scope=sha256(_json([namespace,policy_version]).encode()).hexdigest()
        self.metrics=metrics

    def snapshot(self):
        return self.store.load(self.scope)

    def _mutate(self, operation, transform):
        start = perf_counter()
        outcome = "error"
        try:
            revision, state = self.snapshot()
            updated, should_persist = transform(state)
            if not should_persist:
                outcome = "incomplete"
                return revision, updated
            if updated == state:
                outcome = "unchanged"
                return revision, state
            new_revision = self.store.save(self.scope, revision, updated)
            outcome = "committed"
            return new_revision, updated
        except ConcurrentUpdate:
            outcome = "conflict"
            raise
        finally:
            _record_operation(self.metrics, operation, outcome, perf_counter() - start)

    def ingest(self,findings,*,run_id,complete=False,max_comparisons=1000000):
        def reconcile(state):
            updated = reconcile_lifecycle(
                findings, state, run_id=run_id, namespace=self.namespace,
                policy_version=self.policy_version, complete=complete,
                max_comparisons=max_comparisons,
            )
            return updated, complete

        return self._mutate("incident.ingest", reconcile)

    def decide(self,decision):
        def decide(state):
            if state is None:
                raise ValueError("No persisted incident state")
            return apply_decision(state, decision), True

        return self._mutate("incident.decide", decide)
