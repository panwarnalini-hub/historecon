"""External dataset screening, separate from synthetic benchmarks.

Download only when explicitly invoked. Original data is not bundled.
"""
import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter
from urllib.request import urlopen
from zipfile import ZipFile

from .engine import DiagnosticEngine
from .adaptive import AdaptiveConfig
from .multivariate import MultivariateConfig
from .benchmark import score_samples

TE_REV = "0643318858ce7c87292bd59820b459e12a13d009"
TE_URL = "https://raw.githubusercontent.com/camaramm/tennessee-eastman-profBraatz/" + TE_REV + "/"
UCI_URL = "https://archive.ics.uci.edu/static/public/447/condition+monitoring+of+hydraulic+systems.zip"
START = datetime(2020, 1, 1, tzinfo=timezone.utc)
METHODS = ("PCA_RECONSTRUCTION_ANOMALY", "ISOLATION_FOREST_ANOMALY",
           "MULTIVARIATE_REFERENCE_RANGE_EXCURSION", "DYNAMIC_PCA_ANOMALY")
HYDRAULIC_CHANNELS = ("PS1", "PS2", "PS3", "PS4", "PS5", "PS6",
                      "EPS1", "FS1", "FS2", "TS1", "TS2", "TS3", "TS4", "VS1")
MAX_DOWNLOAD = 120_000_000


def download(url, target):
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        with urlopen(url, timeout=120) as response:
            data = response.read(MAX_DOWNLOAD+1)
        if len(data) > MAX_DOWNLOAD:
            raise ValueError("Download size limit exceeded")
        target.write_bytes(data)
    return target


def digest(path):
    h = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_te(path, training=False):
    import numpy as np
    a = np.loadtxt(path)
    if training and a.shape == (52,500):
        a = a.T
    expected = (500,52) if training else (960,52)
    if a.shape != expected or not np.isfinite(a).all():
        raise ValueError("Unexpected Tennessee Eastman matrix: "+str(a.shape))
    return a


def _observations(matrix, names, start, cadence):
    # These sources lack PI quality/provenance flags. Numeric finite values
    # are marked Good solely as an explicit benchmark adapter convention.
    # Dates are synthetic coordinates, not acquisition timestamps.
    return [dict(tag=tag, timestamp=START+timedelta(seconds=(start+i)*cadence),
                 value=float(v), status="Good", is_recorded=True,
                 operating_mode="benchmark", sampling_interval_seconds=cadence)
            for i,row in enumerate(matrix) for tag,v in zip(names,row)]


def _screen(reference, current, names, cadence, labels, valid=None, cycle_level=False, range_mode="calibrated", dynamic=False):
    n = len(current)
    settings = MultivariateConfig(sampling=AdaptiveConfig(expected_interval_seconds=cadence),
                                 groups=(tuple(names),), max_features=64,
                                 min_train=20 if cycle_level else 60,
                                 min_calibration=10 if cycle_level else 40,
                                 min_consecutive=2 if cycle_level else 3,
                                 range_mode=range_mode,
                                 methods=("pca","isolation_forest","dynamic_pca") if dynamic else ("pca","isolation_forest"),
                                 dynamic_lags=2 if dynamic else 0)
    before = _observations(reference,names,0,cadence)
    after = _observations(current,names,len(reference),cadence)
    t = perf_counter()
    report = DiagnosticEngine().analyze(after,baseline_data=before,multivariate=settings)
    elapsed = perf_counter()-t
    origin=START+timedelta(seconds=len(reference)*cadence)
    valid=set(range(n)) if valid is None else set(valid)
    result={}
    for kind in METHODS:
        if kind == "DYNAMIC_PCA_ANOMALY" and not dynamic:
            continue
        predicted=set()
        for f in report.findings:
            if f.diagnostic_type==kind and set(f.affected_tags)==set(names):
                lo=round((f.first_observed-origin).total_seconds()/cadence)
                hi=round((f.last_observed-origin).total_seconds()/cadence)
                predicted.update(range(max(0,lo),min(n-1,hi)+1))
        # Score only eligible labelled rows; no false-positive claim on excluded rows.
        actual=labels & valid
        pred=predicted & valid
        m=score_samples(actual,pred,n)
        m["tn"]-=n-len(valid)
        m["false_positive_rate"]=m["fp"]/(m["fp"]+m["tn"]) if m["fp"]+m["tn"] else None
        m["labelled_samples"]=len(valid)
        result[kind]=m
    return dict(runtime_seconds=elapsed,metrics=result,findings_by_type=report.summary["findings_by_type"],
                eligibility=report.summary["multivariate_intelligence"])


def tennessee(cache):
    # Use the first 22 continuous measurements; omit asynchronously sampled
    # compositions and manipulated inputs. Select columns with nonzero training variance only.
    import numpy as np
    p=download(TE_URL+"d00.dat",cache/"d00.dat")
    ref=read_te(p,True)
    cols=[i for i in range(22) if np.ptp(ref[:,i])>0]
    names=["XMEAS_%02d"%(i+1) for i in cols]
    results=[]
    hashes={"d00.dat":digest(p)}
    for fault in range(22):
        name="d%02d_te.dat"%fault
        p=download(TE_URL+name,cache/name)
        hashes[name]=digest(p)
        cur=read_te(p)
        labels=set(range(160,960)) if fault else set()
        results.append(dict(fault_id=fault, split="previously_examined" if fault in (0,1,2,6,11) else "new_fault_run",
                            **_screen(ref[:,cols],cur[:,cols],names,180,labels,dynamic=True)))
    return dict(dataset="Tennessee Eastman Process",revision=TE_REV,source=TE_URL,
        training_samples=len(ref),channels=names,files_sha256=hashes,cases=results,
        protocol="Separate normal training run; first 160 test samples normal, remaining samples labelled process fault for nonzero fault IDs. Process labels not sensor-failure labels.")


def read_hydraulic(path):
    import numpy as np
    with ZipFile(path) as z:
        def load(name):
            matches=[p for p in z.namelist() if p.rsplit("/",1)[-1]==name]
            if len(matches)!=1:
                raise ValueError("Missing or ambiguous archive member: "+name)
            with z.open(matches[0]) as stream:
                return np.loadtxt(stream)
        profile=load("profile.txt")
        if profile.shape!=(2205,5):
            raise ValueError("Unexpected hydraulic profile shape")
        features=[]
        for tag in HYDRAULIC_CHANNELS:
            values=load(tag+".txt")
            if values.ndim!=2 or values.shape[0]!=len(profile) or not np.isfinite(values).all():
                raise ValueError("Unexpected hydraulic channel: "+tag)
            features.append(values.mean(axis=1))
            del values
    return np.column_stack(features),profile


def hydraulic(cache):
    import numpy as np
    path=download(UCI_URL,cache/"hydraulic.zip")
    values,profile=read_hydraulic(path)
    healthy=np.all(profile[:,:4]==[100,100,0,130],axis=1)
    stable=profile[:,4]==0
    # Fit only on normal stable cycles from the first half of healthy cycles.
    # Keep all later evaluation cycles in source order; do not stitch
    # unrelated training cycles into a claimed physical time series.
    good=np.flatnonzero(healthy & stable)
    if len(good)<60:
        # A small reference cannot support a 14-dimensional group. Report
        # insufficient evidence rather than adding degraded cycles to normal training.
        # Hold out at least one quarter of stable normal cycles.
        cut = len(good)*3//4
    else:
        cut = len(good)//2
    train=good[:cut]
    if len(train)<16:
        return dict(dataset="UCI Condition monitoring of hydraulic systems",source=UCI_URL,
            archive_sha256=digest(path),status="INSUFFICIENT_NORMAL_REFERENCE",
            stable_normal_cycles=int(len(good)),training_cycles=int(len(train)),metrics={},
            protocol="No degraded or unstable cycle used as normal reference. Insufficient evidence; no accuracy claimed.")
    # Independent evaluation partition: all rows except reference cycles.
    # This is a condition-screening split, NOT prospective chronological validation.
    training_ids=set(train.tolist())
    test=np.array([i for i in range(len(profile)) if i not in training_ids])
    # Select a dimension budget from reference size only, not evaluation scores.
    ncal=max(10,int(len(train)*.3))
    budget=(len(train)-ncal)//3
    cols=[i for i in range(values.shape[1]) if np.ptp(values[train,i])>0][:budget]
    if len(cols)<2 or len(train)-ncal<20:
        return dict(dataset="UCI Condition monitoring of hydraulic systems",source=UCI_URL,
            archive_sha256=digest(path),status="INSUFFICIENT_NORMAL_REFERENCE",
            stable_normal_cycles=int(len(good)),training_cycles=int(len(train)),metrics={},
            protocol="Insufficient normal-only fit/calibration support for two channels; no accuracy claimed.")
    names=[HYDRAULIC_CHANNELS[i] for i in cols]
    # Isolated cycles: disable temporal persistence interpretation by evaluating
    # group screening as an ordered sequence of cycle means. Artificial adjacency
    # is explicitly disclosed; only cycle-level metrics are claimed.
    actual={j for j,i in enumerate(test) if not healthy[i] and stable[i]}
    valid={j for j,i in enumerate(test) if stable[i]}
    result=_screen(values[train][:,cols],values[test][:,cols],names,60,actual,valid,cycle_level=True)
    return dict(dataset="UCI Condition monitoring of hydraulic systems",source=UCI_URL,
        doi="10.24432/C5CW21",license="CC BY 4.0",archive_sha256=digest(path),
        stable_normal_cycles=int(len(good)),training_cycles=len(train),evaluation_cycles=len(test),channels=names,
        training_cycle_indices=train.tolist(),evaluation_cycle_indices=test.tolist(),
        protocol="Stable normal reference cycles only; reference uses half if at least 60 are available, otherwise three quarters; feature count capped by training size in fixed channel order. All remaining cycles evaluated, unstable labels excluded from metrics. Split is nonprospective. One mean per physical channel per 60-second cycle; two consecutive flags required in the evaluation sequence; no within-cycle shape or true temporal latency claim.",
        **result)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset",choices=("both","te","hydraulic"),default="both")
    parser.add_argument("--cache",type=Path,default=Path(".external-data"))
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args(argv)
    result={"schema_version":1,"limitations":["Only group-level process/condition screening is evaluated; previously examined TE runs are development evidence.",
        "No PI quality metadata: finite values marked Good and recorded by adapter convention.",
        "Synthetic timestamps and benchmark context are not measured historian metadata.",
        "Hydraulic cycle means lose within-cycle information; split is not prospective.",
        "No threshold tuning on evaluation labels; no root-cause or online latency claims."]}
    if args.dataset in ("both","te"):
        result["tennessee"]=tennessee(args.cache/"te")
    if args.dataset in ("both","hydraulic"):
        result["hydraulic"]=hydraulic(args.cache/"hydraulic")
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n",encoding="utf-8")


if __name__=="__main__":
    main()
