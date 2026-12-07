"""Capture a synthetic failure/restart evidence record, without publishing."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import json
from historecon.batch import BatchPartition,PartitionInput,JsonDirectoryCheckpoint,run_batch

start=datetime(2025,1,1,tzinfo=timezone.utc)
parts=[BatchPartition(k,(k,),"synthetic-"+k,start,start+timedelta(hours=1)) for k in ("A","B")]
def loader(p):
    rows=[dict(tag=p.tags[0],timestamp=start+timedelta(minutes=i),value=10,status="Good",is_recorded=True) for i in range(20)]
    return PartitionInput(rows,True,p.snapshot_id)
def fail(p):
    if p.partition_id=="B":
        raise RuntimeError("injected failure")
    return loader(p)
with TemporaryDirectory() as folder:
    store=JsonDirectoryCheckpoint(folder)
    args=dict(run_id="synthetic-restart",policy_version="campaign-v1")
    first=run_batch(parts,fail,store,**args)
    retained=store.load(args["run_id"],"A")
    second=run_batch(parts,loader,store,**args)
    assert not first["execution_complete"] and second["execution_complete"]
    assert second["partitions"][0]["state"]=="RESUMED"
    assert second["partitions"][1]["state"]=="SUCCEEDED"
    assert retained==store.load(args["run_id"],"A")
    Path("evidence").mkdir(exist_ok=True)
    Path("evidence/batch-recovery.json").write_text(json.dumps({"fixture":"synthetic","first":first,"second":second,"retained_result_sha256":retained["result_sha256"],"retained_result_unchanged":True,"limitations":"Synthetic recovery test only; extraction completeness is fixture-attested."},indent=2)+"\n")
