from datetime import datetime,timedelta,timezone
import random
from historecon.models import NormalizedObservation,StatusCategory
from historecon.incidents import correlate_status_incidents
from historecon.scale_benchmark import run_scale

START=datetime(2025,1,1,tzinfo=timezone.utc)

def legacy_projection(events, window):
    ordered=sorted(events,key=lambda item:item[0].timestamp)
    result={}
    for start,(obs,_) in enumerate(ordered):
        end=start+1
        while end<len(ordered) and (ordered[end][0].timestamp-obs.timestamp).total_seconds()<=window:
            end+=1
        cluster=ordered[start:end]
        tags=tuple(sorted({r.tag for r,_ in cluster}))
        if len(tags)<2:
            continue
        sources=sorted({r.source for r,_ in cluster if r.source})
        result[(tags,obs.timestamp,cluster[-1][0].timestamp)]=(len(cluster),sources,
             sorted({r.status for r,_ in cluster if r.status}),sorted({c.value for _,c in cluster}))
    return list(result.items())

def test_sliding_window_preserves_legacy_evidence():
    rng=random.Random(42)
    for n in (0,1,20,200):
        events=[]
        for _ in range(n):
            r=NormalizedObservation(tag=rng.choice(("A","B","C")),timestamp=START+timedelta(seconds=rng.randrange(20)),
                                    status=rng.choice(("Bad Input","Comm Fail",None)),source=rng.choice(("X","Y",None)))
            events.append((r,rng.choice((StatusCategory.BAD_QUALITY,StatusCategory.COMMUNICATION_FAILURE))))
        for w in (0,1,5,100):
            actual=[((f.affected_tags,f.first_observed,f.last_observed),
                    (f.evidence["event_count"],f.evidence["shared_sources"],f.evidence["raw_statuses"],
                     f.evidence["status_categories"])) for f in correlate_status_incidents(events,w)]
            assert actual==legacy_projection(events,w)

def test_scale_report_and_determinism():
    a=run_scale(600,4,"quality_burst")
    b=run_scale(600,4,"quality_burst",trace_memory=True)
    assert a["findings_sha256"]==b["findings_sha256"]
    assert a["observations_analyzed"]==600 and a["tags_analyzed"]==4
    assert a["findings_by_type"]["SIMULTANEOUS_STATUS_FAILURE"]>0
    assert b["peak_traced_python_bytes"]>0
