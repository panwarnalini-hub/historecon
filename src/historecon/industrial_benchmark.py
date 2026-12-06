"""Industrial-style synthetic stress cases, not live historian validation."""
import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from importlib.metadata import version, PackageNotFoundError
import json
import math
from pathlib import Path
import platform
import random
from time import perf_counter

from .engine import DiagnosticEngine
from .adaptive import AdaptiveConfig
from .contextual import ContextualConfig
from .multivariate import MultivariateConfig
from .patterns import PatternConfig
from .sensor_health import SensorHealthConfig
from .assessment import AssessmentConfig
from .consolidation import ConsolidationConfig, INTERVAL_TYPES
from .event_metrics import score_events
from .benchmark import score_samples

START = datetime(2025, 2, 1, tzinfo=timezone.utc)
HISTORY = 480
CURRENT = 144
CADENCE = 3600


@dataclass
class IndustrialCase:
    name: str
    reference: list
    current: list
    labels: dict
    period: int = 0
    notes: str = ""


def _row(tag, i, value, load, mode, recorded=True, status="Good"):
    return dict(tag=tag, timestamp=START+timedelta(hours=i), value=value,
                operating_load=load, operating_mode=mode, is_recorded=recorded,
                status=status, sampling_interval_seconds=CADENCE)


def industrial_cases(seed=1701):
    """Independent noise; regime-specific labels are selected before execution."""
    for k,name in enumerate(("variable_load", "normal_start_stop", "irregular_sampling",
                              "interpolated_flatline", "intermittent_fault", "multiple_faults",
                              "changing_cycle", "large_population")):
        rng = random.Random(seed*100+k)
        tags = ("A","B","C") if name != "large_population" else tuple("S%03d"%i for i in range(128))
        def generate(start,n):
            rows=[]
            for i in range(start,start+n):
                phase=i%48
                load=30.0 if phase<24 else 70.0
                mode="RUNNING"
                if name=="normal_start_stop":
                    mode="STOPPED" if phase<12 else "STARTING" if phase<18 else "RUNNING"
                    load=0.0 if mode=="STOPPED" else 30.0 if mode=="STARTING" else 70.0
                if name=="variable_load":
                    load=float((i%48)//12*20+20)
                cycle=12
                if name=="changing_cycle" and i>=HISTORY:
                    cycle=18
                signal=math.sin(2*math.pi*i/cycle)
                if mode=="STOPPED":
                    signal=0.0
                a=load*.08+signal+rng.gauss(0,.06)
                b=2*a+rng.gauss(0,.08)
                c=load*.12+0.4*signal+rng.gauss(0,.07)
                for j,tag in enumerate(tags):
                    value=(a,b,c)[j] if j<3 else load*.05+signal*(1+j/128)+rng.gauss(0,.08)
                    rows.append(_row(tag,i,value,load,mode))
            return rows
        ref,cur=generate(0,HISTORY),generate(HISTORY,CURRENT)
        labels={}
        notes=""
        if name in ("variable_load","normal_start_stop"):
            labels[("CONTEXTUAL_SENSOR_DEVIATION",("A","B"))]=set()
            notes="Normal regime transitions; context must be supplied and respected."
        elif name=="irregular_sampling":
            cur=[r for r in cur if not (r["tag"]=="B" and (r["timestamp"]-START).total_seconds()/3600%11==0)]
            for r in cur:
                if r["tag"]=="B" and int((r["timestamp"]-START).total_seconds()/3600)%7==0:
                    r["timestamp"]+=timedelta(minutes=20)
            notes="Missing and off-grid samples; pattern eligibility should be inspected, not assumed healthy."
        elif name=="interpolated_flatline":
            for r in cur:
                idx=int((r["timestamp"]-START).total_seconds()/3600)-HISTORY
                if r["tag"]=="B" and 48<=idx<96:
                    r["value"]=5.0
                    r["is_recorded"]=False
            labels[("INTERPOLATED_FLATLINE",("B",))]=set(range(48,96))
            notes="Injected acquisition artefact, not labelled physical sensor fault."
        elif name=="intermittent_fault":
            positive=set(range(28,44))|set(range(76,92))
            for r in cur:
                idx=int((r["timestamp"]-START).total_seconds()/3600)-HISTORY
                if r["tag"]=="B" and idx in positive:
                    r["value"]+=3.0
            labels[("CONTEXTUAL_SENSOR_DEVIATION",("A","B"))]=positive
            notes="Two separate residual excursions; intervening normal samples must not become fault coverage."
        elif name=="multiple_faults":
            residual=set(range(28,44))
            bad=set(range(100,116))
            for r in cur:
                idx=int((r["timestamp"]-START).total_seconds()/3600)-HISTORY
                if r["tag"]=="B" and idx in residual:
                    r["value"]+=3.0
                if r["tag"] in ("A","C") and idx in bad:
                    r["status"]="Bad Input"
                    r["value"]=None
            labels[("CONTEXTUAL_SENSOR_DEVIATION",("A","B"))]=residual
            labels[("SIMULTANEOUS_PERSISTENT_QUALITY_FAILURE",("A","C"))]=bad
            notes="Different faults and scopes must remain distinct."
        elif name=="changing_cycle":
            notes="Changed physical cycle is not labelled sensor failure; report findings and model eligibility only."
        else:
            notes="128-tag scaling smoke; univariate adaptive diagnostics, no all-pairs or ML group search."
        yield IndustrialCase(name,ref,cur,labels,0,notes)


def _sample_set(first,last):
    a=max(0,math.ceil((first-START).total_seconds()/CADENCE)-HISTORY)
    b=min(CURRENT-1,math.floor((last-START).total_seconds()/CADENCE)-HISTORY)
    return set(range(a,b+1))


def evaluate_case(case, full=False):
    # Unknown or changing cycle is not forced to the original benchmark period.
    sampling=AdaptiveConfig()
    options=dict(adaptive=sampling,sensor_health=SensorHealthConfig(flatline_seconds=12*CADENCE),
                 contextual=ContextualConfig(sampling=sampling,flatline_range_fraction=.25,
                    flatline_min_windows=3,flatline_sliding_reference=True),
                 assessment=AssessmentConfig(),
                 consolidation=ConsolidationConfig())
    if full and case.name!="large_population":
        options["contextual"]=ContextualConfig(sampling=sampling,relationships=(("B",("A",)),),
            flatline_range_fraction=.25,flatline_min_windows=3,flatline_sliding_reference=True)
        options["multivariate"]=MultivariateConfig(sampling=sampling,groups=(("A","B"),))
        options["patterns"]=PatternConfig(sampling=sampling,tags=("B",),distance_multiplier=1.5,
            min_consecutive=3,report_window_centers=True)
    start=perf_counter()
    report=DiagnosticEngine().analyze(case.current,baseline_data=case.reference,**options)
    elapsed=perf_counter()-start
    consolidated=report.summary["consolidated_incidents"]
    metrics=[]
    for (kind,tags),actual in case.labels.items():
        if kind=="CONTEXTUAL_SENSOR_DEVIATION" and not full:
            continue
        raw=[f for f in report.findings if f.diagnostic_type==kind and tuple(sorted(f.affected_tags))==tags]
        pred=set()
        for f in raw:
            pred |= _sample_set(f.first_observed,f.last_observed)
        envelopes=[i for i in consolidated["incidents"] if i["diagnostic_type"]==kind and tuple(i["affected_tags"])==tags]
        grouped=set()
        for i in envelopes:
            for interval in i["supported_intervals"]:
                grouped |= _sample_set(datetime.fromisoformat(interval["first"]),datetime.fromisoformat(interval["last"]))
        skipped=set(consolidated.get("skipped_finding_ids",[]))
        for f in raw:
            if f.finding_id in skipped or kind not in INTERVAL_TYPES:
                grouped |= _sample_set(f.first_observed,f.last_observed)
        # Evaluate only supported samples, never the filled envelope.
        metrics.append(dict(kind=kind,tags=list(tags),sample=score_samples(actual,pred,CURRENT),
            event=score_events(actual,pred),raw_findings=len(raw),envelopes=len(envelopes),
            supported_coverage_preserved=(grouped==pred) if consolidated["status"]=="COMPLETE" else None))
    return dict(scenario=case.name,notes=case.notes,rows=len(case.current),reference_rows=len(case.reference),
        tags=report.tags_analyzed,runtime_seconds=elapsed,findings_by_type=report.summary["findings_by_type"],
        consolidation_status=consolidated["status"],eligible_findings=consolidated.get("eligible_findings",0),
        envelopes=len(consolidated["incidents"]),metrics=metrics,
        eligibility={k:report.summary[k] for k in ("adaptive_statistics","contextual_sensor_models",
                    "multivariate_intelligence","temporal_pattern_intelligence") if k in report.summary})


def run_industrial(seed=1701,full=False):
    packages={}
    for name in ("historecon","numpy","scikit-learn","stumpy","numba"):
        try:
            packages[name]=version(name)
        except PackageNotFoundError:
            packages[name]=None
    return dict(schema_version=1,seed=seed,full=full,python=platform.python_version(),
        platform=platform.platform(),packages=packages,
        scenarios=[evaluate_case(c,full) for c in industrial_cases(seed)],
        limitations=["Synthetic engineering-style scenarios, not live historian measurements.",
          "Metrics apply only to explicitly labelled method/scope combinations; other findings are descriptive.",
          "No truth labels for irregular sampling or changing cycle; inspect eligibility.",
          "Consolidation counts investigation envelopes, not event accuracy gains.",
          "Runtime is end-to-end, including possible cold backend initialization."])


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full",action="store_true")
    parser.add_argument("--seed",type=int,default=1701)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args(argv)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(run_industrial(args.seed,args.full),indent=2,allow_nan=False)+"\n",encoding="utf-8")


if __name__=="__main__":
    main()
