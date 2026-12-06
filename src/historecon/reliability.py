"""Paired synthetic reliability evaluation. No parameter search on evaluation seeds."""
import argparse
import json
from pathlib import Path

from .benchmark import run_benchmark

DEVELOPMENT_SEEDS = (42, 101, 202, 303, 404, 505)
EVALUATION_SEEDS = (611, 722, 833, 944, 1055)


def aggregate_runs(runs):
    result = {}
    methods = sorted({m for run in runs for m in run["aggregate"]})
    for method in methods:
        rows = [run["aggregate"][method] for run in runs if method in run["aggregate"]]
        counts = {k: sum(row[k] for row in rows) for k in ("tp", "fp", "fn", "tn")}
        tp, fp, fn, tn = (counts[k] for k in ("tp", "fp", "fn", "tn"))
        def ratio(a, b):
            return a/b if b else None
        result[method] = dict(counts, precision=ratio(tp, tp+fp), recall=ratio(tp, tp+fn),
                              f1=ratio(2*tp, 2*tp+fp+fn), false_positive_rate=ratio(fp, fp+tn),
                              evaluated_scenarios=sum(r["evaluated_scenarios"] for r in rows))
        if all("event" in row for row in rows):
            ev = {k: sum(row["event"][k] for row in rows) for k in ("tp","fp","fn")}
            et, ep, en = (ev[k] for k in ("tp","fp","fn"))
            result[method]["event"] = dict(ev, precision=ratio(et,et+ep), recall=ratio(et,et+en), f1=ratio(2*et,2*et+ep+en))
    return result


def compare(full=True, development=DEVELOPMENT_SEEDS, evaluation=EVALUATION_SEEDS):
    if not development or not evaluation or set(development) & set(evaluation):
        raise ValueError("Development and evaluation seeds must be nonempty and disjoint")
    if len(set(development)) != len(development) or len(set(evaluation)) != len(evaluation):
        raise ValueError("Seeds must be unique within each split")
    result = {"schema_version": 1, "full": full, "splits": {},
              "interpretation": "Fixed synthetic profiles, not production calibration or independent plant validation."}
    for split, seeds in (("development", development), ("evaluation", evaluation)):
        profiles = {}
        for profile in ("baseline", "calibrated", "hybrid"):
            runs = [run_benchmark(seed, full=full, profile=profile) for seed in seeds]
            profiles[profile] = {"runs": runs, "aggregate": aggregate_runs(runs)}
        a, b = (profiles[p]["aggregate"] for p in ("baseline", "calibrated"))
        deltas = {}
        for method in sorted(a.keys() & b.keys()):
            deltas[method] = {k: b[method][k]-a[method][k]
                              if a[method][k] is not None and b[method][k] is not None else None
                              for k in ("precision", "recall", "f1", "false_positive_rate")}
        hybrid = profiles["hybrid"]["aggregate"]
        hybrid_deltas = {m: {k: hybrid[m][k]-a[m][k]
                            if hybrid[m][k] is not None and a[m][k] is not None else None
                            for k in ("precision","recall","f1","false_positive_rate")}
                         for m in sorted(a.keys() & hybrid.keys())}
        result["splits"][split] = {"seeds": list(seeds), "profiles": profiles,
                                   "deltas": deltas, "hybrid_deltas": hybrid_deltas}
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    result = compare(full=not args.core)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
