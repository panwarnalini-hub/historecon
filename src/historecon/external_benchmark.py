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
    # Fully healthy stable reference is genuinely scarce. Do not pool degraded
    # cycles into a healthy group. Instead evaluate component-specific condition
    # screening with other component labels used only to define fixed strata.
    # A stratum's baseline is healthy for the target component, not the entire rig.
    results=[]
    levels=([100,100,0,130])
    for target, target_name in enumerate(("cooler","valve","pump","accumulator")):
        others=[j for j in range(4) if j!=target]
        strata=sorted({tuple(row[others]) for row in profile[stable]})
        for stratum in strata:
            mask=stable & np.all(profile[:,others]==stratum,axis=1)
            normal=np.flatnonzero(mask & (profile[:,target]==levels[target]))
            faulty=np.flatnonzero(mask & (profile[:,target]!=levels[target]))
            if len(normal)<40 or not len(faulty):
                continue
            train=normal[:len(normal)*3//4]
            ncal=max(10,int(len(train)*.3))
            budget=(len(train)-ncal)//3
            cols=[i for i in range(values.shape[1]) if np.ptp(values[train,i])>0][:budget]
            if len(cols)<2 or len(train)-ncal<20:
                continue
            test=np.sort(np.concatenate((normal[len(train):],faulty)))
            names=[HYDRAULIC_CHANNELS[i] for i in cols]
            actual={j for j,i in enumerate(test) if profile[i,target]!=levels[target]}
            result=_screen(values[train][:,cols],values[test][:,cols],names,60,actual,cycle_level=True)
            results.append(dict(component=target_name,other_component_conditions=list(map(float,stratum)),
                training_cycles=len(train),evaluation_cycles=len(test),channels=names,
                training_cycle_indices=train.tolist(),evaluation_cycle_indices=test.tolist(),**result))
    return dict(dataset="UCI Condition monitoring of hydraulic systems",source=UCI_URL,
        doi="10.24432/C5CW21",license="CC BY 4.0",archive_sha256=digest(path),
        stable_fully_healthy_cycles=int(np.sum(healthy & stable)),
        fully_healthy_cycles=int(np.sum(healthy)),
        whole_rig_status="INSUFFICIENT_NORMAL_REFERENCE",
        status="COMPONENT_STRATIFIED_SCREENING" if results else "INSUFFICIENT_STRATIFIED_REFERENCE",
        cases=results,metrics={},
        protocol="Whole-rig healthy baseline is insufficient. Component-specific screening within fixed other-component condition strata, using only stable target-optimal reference cycles; other components may be degraded. Ground-truth context is used to define strata, not available in unlabeled deployments. Nonprospective split, no evaluation rows in fit within a stratum. Different component experiments may reuse cycles; no pooled independent accuracy claim. Two consecutive flags in artificial cycle sequence.")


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
