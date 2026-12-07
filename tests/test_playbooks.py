from datetime import datetime,timedelta,timezone
import json
import pytest
from historecon import DiagnosticEngine,DiagnosticConfig,Finding
from historecon.playbooks import InvestigationPlaybook,PlaybookRule,EquipmentContext,apply_playbook

def rule(id="generic",**kw):
    return PlaybookRule(id,("POSSIBLE_FROZEN_SIGNAL",),"Check signal","ENGINEER",("Compare source values",),**kw)
def book(*rules,**kw):
    return InvestigationPlaybook("generic","1",rules,**kw)
def rows():
    start=datetime(2025,1,1,tzinfo=timezone.utc)
    return [dict(tag="A",timestamp=start+timedelta(seconds=i*10),value=5,status="Good",is_recorded=True,operating_mode="RUN") for i in range(4)]
def test_engine_ranked_guidance_and_identity():
    engine=DiagnosticEngine(DiagnosticConfig(frozen_after_seconds=30))
    plain=engine.analyze(rows()).findings[0]
    pb=book(rule(),rule("specific",priority=10,equipment_types=("pump",),sensor_types=("pressure",),
                         evidence_equals=(("recorded_values_only",True),),minimum_duration_seconds=30,
                         escalation_owner="MAINTENANCE",escalation_criteria=("Independent signal confirms abnormality",)))
    report=engine.analyze(rows(),playbook=pb,playbook_context={"A":EquipmentContext("pump","pressure")})
    f=report.findings[0]
    assert f.finding_id==plain.finding_id and f.severity==plain.severity and f.confidence==plain.confidence
    assert f.recommended_action==plain.recommended_action
    hypotheses=f.evidence["investigation_playbook"]["hypotheses"]
    assert [h["rule_id"] for h in hypotheses]==["specific","generic"]
    assert hypotheses[0]["escalation"]["requires_human_review"]
def test_missing_context_and_strict_evidence():
    pb=book(rule("specific",equipment_types=("pump",)),rule("missing",evidence_equals=(("missing",False),)),
            rule("wrong_type",evidence_equals=(("recorded_values_only",1),)),rule())
    f=DiagnosticEngine(DiagnosticConfig(frozen_after_seconds=30)).analyze(rows(),playbook=pb).findings[0]
    assert [h["rule_id"] for h in f.evidence["investigation_playbook"]["hypotheses"]]==["generic"]
def test_all_tags_must_match():
    start=datetime(2025,1,1,tzinfo=timezone.utc)
    f=Finding("POSSIBLE_FROZEN_SIGNAL","medium",("A","B"),start,start,{},"low","E","Check")
    result=apply_playbook([f],book(rule(equipment_types=("pump",))),{"A":EquipmentContext("pump")})
    assert result["findings_enriched"]==0
def test_budget_is_atomic():
    f=DiagnosticEngine(DiagnosticConfig(frozen_after_seconds=30)).analyze(rows()).findings[0]
    result=apply_playbook([f],book(rule("a"),rule("b"),max_rule_checks=1))
    assert result["status"]=="WORK_BUDGET_EXCEEDED"
    assert "investigation_playbook" not in f.evidence
def test_json_schema_and_deterministic_fingerprint():
    payload={"schema_version":1,"name":"test","version":"1","rules":[
        {"rule_id":"b","diagnostic_types":["X"],"hypothesis":"Check","owner":"E","steps":["Inspect"]},
        {"rule_id":"a","diagnostic_types":["X"],"hypothesis":"Check","owner":"E","steps":["Inspect"]}]}
    a=InvestigationPlaybook.from_json(json.dumps(payload))
    payload["rules"].reverse()
    assert a.fingerprint()==InvestigationPlaybook.from_dict(payload).fingerprint()
    with pytest.raises(ValueError):
        InvestigationPlaybook.from_json('{"schema_version":1,"schema_version":1}')
def test_invalid_configuration():
    with pytest.raises(ValueError):
        book(rule(),rule())
    with pytest.raises(ValueError):
        rule(escalation_owner="E")
    with pytest.raises(ValueError):
        rule(evidence_equals=(("x",None),))
    with pytest.raises(ValueError):
        DiagnosticEngine().analyze(rows(),playbook_context={})
