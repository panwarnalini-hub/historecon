"""Declarative, vendor-neutral investigation guidance; no execution of actions."""
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field, asdict
from hashlib import sha256
from math import isfinite
import json


def _name(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Nonempty string required")
    return value.strip()


def _strings(value):
    if not isinstance(value, (list, tuple)):
        raise ValueError("Expected list or tuple of strings")
    return tuple(_name(v) for v in value)


def _scalar(v):
    return type(v) in (str, bool, int, float) and (not isinstance(v, float) or isfinite(v))


def _equal(a, b):
    # False is not zero, and unknown never satisfies an equality predicate.
    return type(a) is type(b) and _scalar(a) and a == b


@dataclass(frozen=True)
class PlaybookRule:
    rule_id: str
    diagnostic_types: tuple
    hypothesis: str
    owner: str
    steps: tuple
    priority: int = 0
    equipment_types: tuple = ()
    sensor_types: tuple = ()
    evidence_equals: tuple = ()
    minimum_duration_seconds: float = 0
    minimum_affected_tags: int = 1
    escalation_owner: str = ""
    escalation_criteria: tuple = ()

    def __post_init__(self):
        for k in ("rule_id", "hypothesis", "owner"):
            object.__setattr__(self, k, _name(getattr(self, k)))
        for k in ("diagnostic_types", "steps", "equipment_types", "sensor_types", "escalation_criteria"):
            object.__setattr__(self, k, _strings(getattr(self, k)))
        if not self.diagnostic_types or not self.steps:
            raise ValueError("Diagnostic types and investigation steps are required")
        if type(self.priority) is not int or type(self.minimum_affected_tags) is not int or self.minimum_affected_tags < 1:
            raise ValueError("Invalid priority or tag threshold")
        d = self.minimum_duration_seconds
        if type(d) not in (int,float) or not isfinite(d) or d < 0:
            raise ValueError("Invalid duration threshold")
        if not isinstance(self.escalation_owner, str) or bool(self.escalation_owner.strip()) != bool(self.escalation_criteria):
            raise ValueError("Escalation owner and criteria must be supplied together")
        if not isinstance(self.evidence_equals, (tuple,list)):
            raise ValueError("Expected evidence predicate pairs")
        predicates = []
        for pair in self.evidence_equals:
            if not isinstance(pair,(tuple,list)) or len(pair)!=2 or not _scalar(pair[1]):
                raise ValueError("Evidence predicates require path and non-null scalar")
            path = _name(pair[0])
            if any(not part for part in path.split(".")):
                raise ValueError("Invalid evidence path")
            predicates.append((path,pair[1]))
        if len({p for p,_ in predicates}) != len(predicates):
            raise ValueError("Duplicate evidence predicate")
        object.__setattr__(self,"evidence_equals",tuple(sorted(predicates)))


@dataclass(frozen=True)
class EquipmentContext:
    equipment_type: str = ""
    sensor_type: str = ""

    def __post_init__(self):
        for k in ("equipment_type","sensor_type"):
            value=getattr(self,k)
            if not isinstance(value,str):
                raise TypeError("Context types must be strings")
            object.__setattr__(self,k,value.strip())


@dataclass(frozen=True)
class InvestigationPlaybook:
    name: str
    version: str
    rules: tuple
    max_rule_checks: int = 1000000

    def __post_init__(self):
        for k in ("name","version"):
            object.__setattr__(self,k,_name(getattr(self,k)))
        if not isinstance(self.rules,(tuple,list)) or any(not isinstance(r,PlaybookRule) for r in self.rules):
            raise TypeError("Expected PlaybookRule objects")
        if len({r.rule_id for r in self.rules}) != len(self.rules):
            raise ValueError("Duplicate rule ID")
        if type(self.max_rule_checks) is not int or self.max_rule_checks < 1:
            raise ValueError("Invalid rule check budget")
        object.__setattr__(self,"rules",tuple(sorted(self.rules,key=lambda r:(-r.priority,r.rule_id))))

    @classmethod
    def from_dict(cls, payload):
        """Strict JSON-compatible schema; unknown fields fail at construction."""
        if not isinstance(payload,Mapping):
            raise TypeError("Expected playbook mapping")
        data=dict(payload)
        if data.pop("schema_version",None)!=1:
            raise ValueError("Unsupported playbook schema")
        if not isinstance(data.get("rules"),(list,tuple)):
            raise ValueError("Rules list required")
        data["rules"]=tuple(PlaybookRule(**r) for r in data["rules"])
        return cls(**data)

    @classmethod
    def from_json(cls, source):
        def unique(pairs):
            result={}
            for k,v in pairs:
                if k in result:
                    raise ValueError("Duplicate JSON key")
                result[k]=v
            return result
        return cls.from_dict(json.loads(source,object_pairs_hook=unique))

    def fingerprint(self):
        return sha256(json.dumps(asdict(self),sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def _value(evidence,path):
    v=evidence
    for part in path.split("."):
        if not isinstance(v,Mapping) or part not in v:
            return None
        v=v[part]
    return v


def apply_playbook(findings, playbook, context=None):
    """Attach ranked guidance atomically; all affected tags must match metadata."""
    if not isinstance(playbook,InvestigationPlaybook):
        raise TypeError("playbook must be InvestigationPlaybook")
    if context is not None and (not isinstance(context,Mapping) or any(
            not isinstance(k,str) or not isinstance(v,EquipmentContext) for k,v in context.items())):
        raise TypeError("playbook_context must map tags to EquipmentContext")
    context=context or {}
    index=defaultdict(list)
    for rule in playbook.rules:
        for kind in set(rule.diagnostic_types):
            index[kind].append(rule)
    pending=[]
    checks=0
    fingerprint=playbook.fingerprint()
    for f in findings:
        ranked=[]
        duration=(f.last_observed-f.first_observed).total_seconds()
        tags=tuple(sorted(set(f.affected_tags)))
        for rule in index.get(f.diagnostic_type,()):
            checks+=1
            if checks>playbook.max_rule_checks:
                return {"status":"WORK_BUDGET_EXCEEDED","findings_enriched":0,"rule_checks":checks}
            if duration<rule.minimum_duration_seconds or len(tags)<rule.minimum_affected_tags:
                continue
            if rule.equipment_types and (not tags or any(t not in context or context[t].equipment_type not in rule.equipment_types for t in tags)):
                continue
            if rule.sensor_types and (not tags or any(t not in context or context[t].sensor_type not in rule.sensor_types for t in tags)):
                continue
            if any(not _equal(_value(f.evidence,p),v) for p,v in rule.evidence_equals):
                continue
            ranked.append({"rule_id":rule.rule_id,"hypothesis":rule.hypothesis,
                           "owner":rule.owner,"steps":list(rule.steps),"priority":rule.priority,
                           "matched_evidence_paths":[p for p,_ in rule.evidence_equals],
                           "escalation":{"owner":rule.escalation_owner,"criteria":list(rule.escalation_criteria),
                                         "requires_human_review":True} if rule.escalation_criteria else None})
        if ranked:
            pending.append((f,{"name":playbook.name,"version":playbook.version,"sha256":fingerprint,
                               "hypotheses":ranked,"interpretation":"Ranked investigation guidance only; not verified cause, probability or authorized action."}))
    for finding,annotation in pending:
        finding.evidence["investigation_playbook"]=annotation
    return {"status":"COMPLETE","name":playbook.name,"version":playbook.version,
            "sha256":fingerprint,"findings_enriched":len(pending),"rule_checks":checks}
