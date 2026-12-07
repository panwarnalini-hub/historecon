from datetime import datetime,timedelta,timezone
import pytest
from historecon.batch import BatchPartition,BatchLimits,PartitionInput,JsonDirectoryCheckpoint,run_batch

START=datetime(2025,1,1,tzinfo=timezone.utc)
def part(id,tag):
    return BatchPartition(id,(tag,),"snapshot-"+id,START,START+timedelta(hours=1))
def rows(p,n=4):
    return (dict(tag=p.tags[0],timestamp=START+timedelta(seconds=i),value=i,status="Good",is_recorded=True) for i in range(n))
def load(p):
    return PartitionInput(rows(p),True,p.snapshot_id)
def run(parts,loader,store,**kw):
    return run_batch(parts,loader,store,run_id="run1",policy_version="policy1",**kw)

def test_partial_failure_and_resume(tmp_path):
    store=JsonDirectoryCheckpoint(tmp_path)
    parts=[part("a","A"),part("b","B")]
    def failing(p):
        if p.partition_id=="b":
            raise RuntimeError("secret connection string")
        return load(p)
    first=run(parts,failing,store)
    assert not first["execution_complete"]
    assert first["partitions"][1]["error_code"]=="RuntimeError"
    called=[]
    def retry(p):
        called.append(p.partition_id)
        return load(p)
    second=run(parts,retry,store)
    assert second["execution_complete"]
    assert called==["b"]
    assert second["partitions"][0]["state"]=="RESUMED"
    assert store.load("run1","a")["result"]["observations_analyzed"]==4

def test_limits_and_incomplete_snapshot(tmp_path):
    store=JsonDirectoryCheckpoint(tmp_path)
    p=part("a","A")
    r=run([p],load,store,limits=BatchLimits(max_rows_per_partition=3))
    assert r["partitions"][0]["error_code"]=="ROW_LIMIT_EXCEEDED"
    assert store.load("run1","a") is None
    with pytest.raises(ValueError,match="manifest"):
        run([p],load,store)
    r=run_batch([p],lambda p:PartitionInput(rows(p),False,p.snapshot_id),store,run_id="run2",policy_version="1")
    assert not r["execution_complete"]

def test_disjoint_partitions_required(tmp_path):
    with pytest.raises(ValueError,match="disjoint"):
        run([part("a","A"),part("b","A")],load,JsonDirectoryCheckpoint(tmp_path))

def test_missing_tags_and_outside_scope(tmp_path):
    p=part("a","A")
    store=JsonDirectoryCheckpoint(tmp_path)
    r=run([p],lambda p:PartitionInput([],True,p.snapshot_id),store)
    assert r["partitions"][0]["error_code"]=="MISSING_CURRENT_TAGS"
    def bad(p):
        return PartitionInput([dict(tag="B",timestamp=START,is_recorded=True)],True,p.snapshot_id)
    assert run([p],bad,store)["partitions"][0]["error_code"]=="ROW_OUTSIDE_TAG_SCOPE"

def test_checkpoint_integrity(tmp_path):
    p=part("a","A")
    store=JsonDirectoryCheckpoint(tmp_path)
    assert run([p],load,store)["execution_complete"]
    record=store.load("run1","a")
    record["result"]["observations_analyzed"]=999
    store.save("run1","a",record)
    r=run([p],load,store)
    assert not r["execution_complete"]
    assert r["partitions"][0]["error_code"]=="CHECKPOINT_INTEGRITY_FAILURE"

def test_reference_contract(tmp_path):
    p=BatchPartition("a",("A",),"cur",START,START+timedelta(hours=1),
                     "ref",START-timedelta(hours=1),START)
    def loader(p):
        ref=[dict(tag="A",timestamp=START-timedelta(minutes=1),value=1,status="Good",is_recorded=True)]
        return PartitionInput(rows(p),True,"cur",ref,True,"ref")
    r=run([p],loader,JsonDirectoryCheckpoint(tmp_path))
    assert r["execution_complete"]

def test_half_open_boundary_and_provenance(tmp_path):
    p=part("a","A")
    store=JsonDirectoryCheckpoint(tmp_path)
    def loader(p):
        return PartitionInput([dict(tag="A",timestamp=START+timedelta(hours=1),is_recorded=True)],True,p.snapshot_id)
    assert run([p],loader,store)["partitions"][0]["error_code"]=="ROW_OUTSIDE_TIME_SCOPE"
    def unknown(p):
        return PartitionInput([dict(tag="A",timestamp=START)],True,p.snapshot_id)
    assert run([p],unknown,store)["partitions"][0]["error_code"]=="EXPLICIT_PROVENANCE_REQUIRED"


def test_batch_metrics_count_resume_and_failure_without_labels(tmp_path):
    from historecon.observability import WorkerMetrics

    metrics = WorkerMetrics()
    store = JsonDirectoryCheckpoint(tmp_path)
    first, second = part("private-a", "private-tag-a"), part("private-b", "private-tag-b")

    def fail_one(p):
        if p == second:
            raise RuntimeError("private error")
        return load(p)

    assert not run([first, second], fail_one, store, metrics=metrics)["execution_complete"]
    assert run([first, second], load, store, metrics=metrics)["execution_complete"]
    with pytest.raises(ValueError, match="manifest"):
        run([first], load, store, metrics=metrics)
    snapshot = metrics.snapshot()
    assert snapshot["counters"] == {
        "batch.run.incomplete": 1, "batch.run.complete": 1, "batch.run.error": 1,
        "batch.partition.succeeded": 2, "batch.partition.failed": 1,
        "batch.partition.resumed": 1,
    }
    assert snapshot["durations"]["batch.run"]["count"] == 3
    assert "private" not in str(snapshot)


def test_failed_instrumentation_cannot_change_batch_result(tmp_path):
    class UnavailableCollector:
        def increment(self, name, amount=1):
            raise RuntimeError("exporter unavailable")

    store = JsonDirectoryCheckpoint(tmp_path)
    assert run([part("a", "A")], load, store, metrics=UnavailableCollector())["execution_complete"]
