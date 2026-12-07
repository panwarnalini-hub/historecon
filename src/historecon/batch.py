"""Bounded, resumable execution of explicit independent diagnostic scopes."""
from collections.abc import Mapping
from dataclasses import dataclass, asdict
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from typing import Optional
import json
import os
import tempfile

from .engine import DiagnosticEngine
from .normalize import _timestamp
from .observability import _record_operation


def _digest(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def _name(v):
    if not isinstance(v,str) or not v.strip():
        raise ValueError("Nonempty identifier required")
    return v


@dataclass(frozen=True)
class BatchPartition:
    partition_id: str
    tags: tuple
    snapshot_id: str
    start: str
    end: str
    reference_snapshot_id: Optional[str] = None
    reference_start: Optional[str] = None
    reference_end: Optional[str] = None

    def __post_init__(self):
        for v in (self.partition_id,self.snapshot_id):
            _name(v)
        if not isinstance(self.tags,(list,tuple)) or not self.tags or len(set(self.tags))!=len(self.tags):
            raise ValueError("Unique explicit partition tags required")
        object.__setattr__(self,"tags",tuple(sorted(_name(t) for t in self.tags)))
        for name in ("start","end"):
            object.__setattr__(self,name,_timestamp(getattr(self,name)).isoformat())
        if _timestamp(self.start)>=_timestamp(self.end):
            raise ValueError("Invalid current interval")
        if any(v is not None for v in (self.reference_snapshot_id,self.reference_start,self.reference_end)):
            _name(self.reference_snapshot_id)
            for name in ("reference_start","reference_end"):
                object.__setattr__(self,name,_timestamp(getattr(self,name)).isoformat())
            if not _timestamp(self.reference_start)<_timestamp(self.reference_end)<=_timestamp(self.start):
                raise ValueError("Reference must be strictly earlier (half-open intervals)")


@dataclass(frozen=True)
class BatchLimits:
    max_rows_per_partition: int = 100000
    max_reference_rows_per_partition: int = 100000
    max_findings_per_partition: int = 10000
    max_partitions: int = 10000
    max_result_bytes_per_partition: int = 16000000

    def __post_init__(self):
        for v in asdict(self).values():
            if type(v) is not int or v<1:
                raise ValueError("Limits must be positive integers")


@dataclass
class PartitionInput:
    """Loader attestation; complete means source extraction finished, not healthy."""
    rows: object
    complete: bool
    snapshot_id: str
    reference_rows: object = None
    reference_complete: bool = False
    reference_snapshot_id: Optional[str] = None


class PartitionRejected(ValueError):
    """A partition failed a declared input or output contract."""


def _collect(rows, partition, limit, reference=False):
    if rows is None:
        raise PartitionRejected("MISSING_ROWS")
    start,end=(_timestamp(partition.reference_start),_timestamp(partition.reference_end)) if reference else (_timestamp(partition.start),_timestamp(partition.end))
    tags=set(partition.tags)
    result=[]
    for row in rows:
        if len(result)>=limit:
            raise PartitionRejected("ROW_LIMIT_EXCEEDED")
        if not isinstance(row,Mapping) or row.get("tag") not in tags:
            raise PartitionRejected("ROW_OUTSIDE_TAG_SCOPE")
        ts=_timestamp(row["timestamp"])
        if not start<=ts<end:
            raise PartitionRejected("ROW_OUTSIDE_TIME_SCOPE")
        if type(row.get("is_recorded")) is not bool:
            raise PartitionRejected("EXPLICIT_PROVENANCE_REQUIRED")
        result.append(dict(row))
    return result


class JsonDirectoryCheckpoint:
    """Single-writer, atomic file replacement; external locks for shared writers."""
    def __init__(self,directory):
        self.directory=Path(directory)
        self.directory.mkdir(parents=True,exist_ok=True)

    def _path(self,run_id,partition_id):
        return self.directory/(_digest([run_id,partition_id])+".json")

    def load(self,run_id,partition_id):
        path=self._path(run_id,partition_id)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def save(self,run_id,partition_id,record):
        path=self._path(run_id,partition_id)
        temporary=None
        try:
            with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=self.directory,delete=False) as stream:
                temporary=stream.name
                json.dump(record,stream,sort_keys=True,allow_nan=False,separators=(",",":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary,path)
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)


def run_batch(partitions, loader, checkpoint, *, run_id, policy_version,
              engine_factory=DiagnosticEngine, options_factory=None, limits=None, metrics=None):
    """Execute sequentially; retain results in checkpoints, not a fleet-wide report.

    Each partition must be a complete independent dependency group. The loader
    attests immutable snapshot IDs and extraction completeness. A completed run
    is not proof of detector eligibility, physical health or source completeness.
    Pass an optional WorkerMetrics collector for aggregate execution telemetry.
    """
    started = perf_counter()
    try:
        result = _execute_batch(
            partitions, loader, checkpoint, run_id=run_id, policy_version=policy_version,
            engine_factory=engine_factory, options_factory=options_factory, limits=limits,
        )
    except Exception:
        _record_operation(metrics, "batch.run", "error", perf_counter() - started)
        raise
    if metrics is not None:
        counts = {"batch.partition.succeeded": 0, "batch.partition.resumed": 0,
                  "batch.partition.failed": 0}
        for partition in result["partitions"]:
            counts["batch.partition." + partition["state"].lower()] += 1
        _record_operation(metrics, "batch.run", result["status"].lower(),
                          perf_counter() - started, counts)
    return result


def _execute_batch(partitions, loader, checkpoint, *, run_id, policy_version,
                   engine_factory, options_factory, limits):
    _name(run_id)
    _name(policy_version)
    limits=limits if limits is not None else BatchLimits()
    if not isinstance(limits,BatchLimits):
        raise TypeError("Expected BatchLimits")
    manifest=[]
    seen_ids=set()
    seen_tags=set()
    for p in partitions:
        if len(manifest)>=limits.max_partitions:
            raise ValueError("Partition limit exceeded")
        if not isinstance(p,BatchPartition):
            raise TypeError("Expected BatchPartition")
        if p.partition_id in seen_ids or seen_tags.intersection(p.tags):
            raise ValueError("Partition IDs and tag scopes must be disjoint")
        seen_ids.add(p.partition_id)
        seen_tags.update(p.tags)
        manifest.append(p)
    if not manifest:
        raise ValueError("No partitions supplied")
    manifest.sort(key=lambda p:p.partition_id)
    manifest_hash=_digest([policy_version,asdict(limits),[asdict(p) for p in manifest]])
    # Bind each run ID to exactly one manifest before execution. This includes
    # failures, so a retry cannot silently change scope or snapshot.
    header_id="__batch_manifest__"
    if header_id in seen_ids:
        raise ValueError("Reserved partition ID")
    header=checkpoint.load(run_id,header_id)
    if header is None:
        checkpoint.save(run_id,header_id,{"schema_version":1,"manifest_sha256":manifest_hash})
    elif header!={"schema_version":1,"manifest_sha256":manifest_hash}:
        raise ValueError("Run ID reused with a different manifest or policy")
    outcomes=[]
    for p in manifest:
        started=perf_counter()
        try:
            old=checkpoint.load(run_id,p.partition_id)
            if old is not None:
                if old.get("manifest_sha256")!=manifest_hash or old.get("partition_id")!=p.partition_id or old.get("schema_version")!=1:
                    raise PartitionRejected("CHECKPOINT_MISMATCH")
                if old.get("state")!="SUCCEEDED" or _digest(old.get("result"))!=old.get("result_sha256"):
                    raise PartitionRejected("CHECKPOINT_INTEGRITY_FAILURE")
                outcomes.append({"partition_id":p.partition_id,"state":"RESUMED",
                                 "finding_count":len(old["result"]["findings"])})
                continue
            supplied=loader(p)
            if not isinstance(supplied,PartitionInput):
                raise PartitionRejected("INVALID_LOADER_RESPONSE")
            if supplied.complete is not True or supplied.snapshot_id!=p.snapshot_id:
                raise PartitionRejected("INCOMPLETE_OR_MISMATCHED_SNAPSHOT")
            current=_collect(supplied.rows,p,limits.max_rows_per_partition)
            if not current or {r["tag"] for r in current}!=set(p.tags):
                raise PartitionRejected("MISSING_CURRENT_TAGS")
            reference=None
            if p.reference_snapshot_id is not None:
                if supplied.reference_complete is not True or supplied.reference_snapshot_id!=p.reference_snapshot_id:
                    raise PartitionRejected("INCOMPLETE_OR_MISMATCHED_REFERENCE")
                reference=_collect(supplied.reference_rows,p,limits.max_reference_rows_per_partition,True)
                if {r["tag"] for r in reference}!=set(p.tags):
                    raise PartitionRejected("MISSING_REFERENCE_TAGS")
            elif supplied.reference_rows is not None or supplied.reference_snapshot_id is not None:
                raise PartitionRejected("UNDECLARED_REFERENCE")
            options=dict(options_factory(p)) if options_factory else {}
            if "baseline_data" in options:
                raise PartitionRejected("REFERENCE_MUST_USE_LOADER")
            # Prevent freshness options from introducing undeclared tag scopes.
            cadence=options.get("expected_cadence")
            if cadence is not None and not set(cadence)<=set(p.tags):
                raise PartitionRejected("CADENCE_OUTSIDE_TAG_SCOPE")
            report=engine_factory().analyze(current,baseline_data=reference,**options)
            if len(report.findings)>limits.max_findings_per_partition:
                raise PartitionRejected("FINDING_LIMIT_EXCEEDED")
            if any(not f.affected_tags or not set(f.affected_tags)<=set(p.tags) for f in report.findings):
                raise PartitionRejected("FINDING_OUTSIDE_TAG_SCOPE")
            result={"findings":[f.to_dict() for f in report.findings],
                    "summary":report.summary,"observations_analyzed":report.observations_analyzed,
                    "tags_analyzed":report.tags_analyzed}
            # Enforce JSON contract and retained payload cap, not a hard RSS cap.
            encoded=json.dumps(result,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
            if len(encoded)>limits.max_result_bytes_per_partition:
                raise PartitionRejected("RESULT_LIMIT_EXCEEDED")
            checkpoint.save(run_id,p.partition_id,{"schema_version":1,"manifest_sha256":manifest_hash,
                "partition_id":p.partition_id,"state":"SUCCEEDED","result":result,
                "result_sha256":sha256(encoded).hexdigest()})
            outcomes.append({"partition_id":p.partition_id,"state":"SUCCEEDED",
                "finding_count":len(report.findings),"elapsed_seconds":perf_counter()-started})
        except Exception as exc:
            # Do not leak raw source errors, connection strings or observation data.
            outcomes.append({"partition_id":p.partition_id,"state":"FAILED",
                "error_code":str(exc) if isinstance(exc,PartitionRejected) else type(exc).__name__,
                "elapsed_seconds":perf_counter()-started})
        finally:
            # Avoid retaining the prior partition while the next is loaded.
            supplied=current=reference=report=result=encoded=old=None
    complete=all(x["state"] in ("SUCCEEDED","RESUMED") for x in outcomes)
    return {"schema_version":1,"run_id":run_id,"policy_version":policy_version,
            "manifest_sha256":manifest_hash,"execution_complete":complete,
            "status":"COMPLETE" if complete else "INCOMPLETE",
            "partitions":outcomes,"scope":"independent declared tag groups; no cross-partition correlation",
            "interpretation":"Execution completeness only; inspect detector eligibility before reconciliation."}
