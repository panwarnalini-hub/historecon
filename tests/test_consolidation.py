from datetime import datetime, timedelta, timezone
import json
import pytest

from historecon import ConsolidationConfig, DiagnosticConfig, DiagnosticEngine, Finding
from historecon.consolidation import consolidate_findings
from historecon.normalize import normalize_observations
from historecon.industrial_benchmark import industrial_cases, evaluate_case

START=datetime(2025,1,1,tzinfo=timezone.utc)


def rows():
    return [dict(tag=t,timestamp=START+timedelta(hours=i),value=10.0,
                 status="Good",operating_mode="RUNNING",operating_load=50,is_recorded=True)
            for t in ("A","B") for i in range(16)]


def finding(fid,start,end,kind="CONTEXTUAL_SENSOR_DEVIATION",target="B",tags=("A","B")):
    return Finding(kind,"medium",tags,START+timedelta(hours=start),
                   START+timedelta(hours=end),
                   dict(target=target,operating_mode_key="running",
                        operating_load_band_index=10,recorded_values_only=True),
                   "moderate","OPERATIONS","Investigate",fid)


def group(findings,data=None,settings=None):
    return consolidate_findings(findings,normalize_observations(rows() if data is None else data),
                                DiagnosticConfig(),settings or ConsolidationConfig())


def test_grouping_preserves_support_and_original_findings():
    f=[finding("one",1,3),finding("two",5,8)]
    before=[x.to_dict() for x in f]
    result=group(f)
    assert result["status"]=="COMPLETE"
    assert len(result["incidents"])==1
    incident=result["incidents"][0]
    assert incident["supporting_finding_ids"]==["one","two"]
    assert len(incident["supported_intervals"])==2
    assert incident["unflagged_gaps"][0]["unflagged_samples"]==1
    assert not incident["continuous_fault_established"]
    assert before==[x.to_dict() for x in f]
    assert group(list(reversed(f)))["incidents"]==result["incidents"]
    json.dumps(result,allow_nan=False)


@pytest.mark.parametrize("barrier",["missing","duplicate","quality","mode","load","provenance","irregular"])
def test_no_bridge_across_evidence_barriers(barrier):
    data=rows()
    target=next(r for r in data if r["tag"]=="B" and r["timestamp"]==START+timedelta(hours=4))
    if barrier=="missing":
        data.remove(target)
    elif barrier=="duplicate":
        data.append(dict(target))
    elif barrier=="quality":
        target["status"]="Bad Input"
    elif barrier=="mode":
        target["operating_mode"]="STOPPED"
    elif barrier=="load":
        target["operating_load"]=80
    elif barrier=="provenance":
        target["is_recorded"]=False
    else:
        target["timestamp"]+=timedelta(minutes=15)
    assert len(group([finding("one",1,3),finding("two",5,8)],data)["incidents"])==2


def test_no_merge_across_scopes_methods_long_gaps_or_caps():
    assert len(group([finding("one",1,3),finding("two",6,8)])["incidents"])==2
    assert len(group([finding("one",1,3),finding("two",5,8,target="A")])["incidents"])==2
    assert len(group([finding("one",1,3),finding("two",5,8,kind="PCA_RECONSTRUCTION_ANOMALY")])["incidents"])==2
    result=group([finding("one",1,3),finding("two",5,8)],settings=ConsolidationConfig(max_incident_samples=5))
    assert len(result["incidents"])==2
    assert group([finding("one",1,8)],settings=ConsolidationConfig(max_incident_samples=5))["skipped_finding_ids"]==["one"]


def test_default_budget_and_context():
    assert "consolidated_incidents" not in DiagnosticEngine().analyze([]).summary
    assert DiagnosticEngine().analyze([],consolidation=ConsolidationConfig()).summary["consolidated_incidents"]["incidents"]==[]
    assert group([],settings=ConsolidationConfig(max_work=1))["status"]=="WORK_BUDGET_EXCEEDED"
    f=finding("unknown",1,3)
    f.evidence["operating_mode_key"]=None
    assert group([f])["skipped_finding_ids"]==["unknown"]


def test_scenario_labels_and_core_quality():
    cases={c.name:c for c in industrial_cases()}
    assert len(cases)==8
    assert len(cases["large_population"].current)==128*144
    result=evaluate_case(cases["interpolated_flatline"])
    metric=result["metrics"][0]
    assert metric["sample"]["tp"]==48
    assert metric["supported_coverage_preserved"]
    result=evaluate_case(cases["multiple_faults"])
    assert result["metrics"][0]["sample"]["tp"]==16
    json.dumps(result,allow_nan=False)
