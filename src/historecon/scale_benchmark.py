"""Reproducible synthetic scale profiling; not a production capacity guarantee."""
import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import platform
from pathlib import Path
from time import perf_counter
import tracemalloc
from collections import Counter

from .engine import DiagnosticEngine
from .config import DiagnosticConfig

START = datetime(2025, 1, 1, tzinfo=timezone.utc)


def generate_rows(observations, tags, scenario):
    for index in range(observations):
        tag, sample = index % tags, index // tags
        bad = scenario == "quality_burst" and 10 <= sample % 100 < 20
        yield {"tag": "sensor_%06d" % tag, "timestamp": START+timedelta(seconds=sample*60),
               "value": None if bad else float(sample % 31),
               "status": "Bad Input" if bad else "Good", "is_recorded": True,
               "operating_mode": "RUN", "sampling_interval_seconds": 60}


def run_scale(observations, tags, scenario="healthy", trace_memory=False):
    if type(observations) is not int or type(tags) is not int or not 1 <= tags <= observations:
        raise ValueError("Require positive observations and tags <= observations")
    if scenario not in ("healthy","quality_burst"):
        raise ValueError("Unknown scale scenario")
    if trace_memory and tracemalloc.is_tracing():
        raise RuntimeError("Profiling requires ownership of tracemalloc")
    engine = DiagnosticEngine(DiagnosticConfig(frozen_after_seconds=300))
    if trace_memory:
        tracemalloc.start()
    start = perf_counter()
    try:
        report = engine.analyze(generate_rows(observations, tags, scenario))
        elapsed = perf_counter()-start
        peak = tracemalloc.get_traced_memory()[1] if trace_memory else None
    finally:
        if trace_memory:
            tracemalloc.stop()
    digest = sha256()
    for finding in report.findings:
        digest.update(json.dumps(finding.to_dict(),sort_keys=True,separators=(",",":"),allow_nan=False).encode())
        digest.update(b"\n")
    counts = dict(Counter(f.diagnostic_type for f in report.findings))
    return {"schema_version":1,"scenario":scenario,"observations":observations,"tags":tags,
            "observations_analyzed":report.observations_analyzed,"tags_analyzed":report.tags_analyzed,
            "elapsed_seconds":elapsed,"observations_per_second":observations/elapsed if elapsed else None,
            "peak_traced_python_bytes":peak,"memory_tracing_enabled":trace_memory,
            "findings_by_type":counts,"findings_sha256":digest.hexdigest(),
            "python_version":platform.python_version(),"platform":platform.platform(),
            "scope":"core engine including normalization; synthetic generator input; optional ML disabled",
            "limitations":["Tracemalloc excludes native allocations and changes runtime.",
                           "Results depend on tag count, event density, hardware and detector settings.",
                           "Output size itself may dominate dense multi-tag correlations."]}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--observations",type=int,default=10000)
    parser.add_argument("--tags",type=int,default=10)
    parser.add_argument("--scenario",choices=("healthy","quality_burst"),default="healthy")
    parser.add_argument("--trace-memory",action="store_true")
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args(argv)
    result=run_scale(args.observations,args.tags,args.scenario,args.trace_memory)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print(json.dumps(result,sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
