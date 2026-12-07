# Scale profiling

PR scale smoke checks record 10k and 100k healthy observations and a 10k quality-burst profile. Larger 100k/1M/10M healthy profiles are explicitly requested via workflow dispatch or locally. The 10M target can exceed available memory; run only in a suitably provisioned isolated environment. These are not supported production capacity claims.

```bash
python -m historecon.scale_benchmark --observations 100000 --tags 100 --output scale.json
python -m historecon.scale_benchmark --observations 10000 --tags 10 --scenario quality_burst --trace-memory --output memory.json
```

The generator avoids a separate full input dictionary list. Timed scope includes generation, normalization and core analysis; hashing occurs after measurement. Traced peak is Python allocation peak, not RSS or native memory. Run with and without tracing separately; do not compare traced timing with untraced timing. Record machine resources externally. Compare finding digests for the same scenario, configuration and code revision. No fixed timing assertions on shared runners. Optional ML, distributed execution, source extraction, persistence and network I/O are excluded.

Status correlation now maintains incremental sliding-window counters rather than repeatedly scanning every event in each anchored window. Sorting remains O(n log n), window updates O(n), output materialization remains dependent on distinct tag/status/source counts and number of findings. Dense output can still exhaust memory. Randomized regression tests compare ordered windows and evidence with the previous algorithm including duplicate timestamps. Normalization sorts its owned list in place. Actual speedup must be measured against the prior revision on identical inputs and hardware; no improvement percentage is asserted.
