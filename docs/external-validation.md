# External dataset validation

Run explicitly from a checkout with the optional ML dependencies:

```bash
pip install -e ".[ml]"
python -m historecon.external_benchmark --dataset both --output external-results.json
```

Sources are downloaded to .external-data by default; keep raw files out of source control. The workflow publishes metrics, not raw datasets.

## Tennessee Eastman

Source: https://github.com/camaramm/tennessee-eastman-profBraatz (pinned commit 0643318858ce7c87292bd59820b459e12a13d009). Credit: Downs and Vogel; Russell, Chiang and Braatz; University of Illinois copyright 1998–2002. See upstream README and LICENSE. The benchmark uses external files without redistributing them. This is simulated process data, not a physical historian. Normal d00.dat (500 by 52 after orientation correction) is the only training run. Evaluate normal d00_te and faults 1, 2, 6 and 11, each 960 samples, with zero-based fault onset index 160. Select the first 22 continuous measurements with nonzero normal training variance. Sampling interval is three minutes. No evaluation labels enter the diagnostic engine.

## Hydraulic systems

Source: Helwig, N., Pignanelli, E., and Schütze, A. (2015). Condition monitoring of hydraulic systems [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CW21. CC BY 4.0. Experimental hydraulic test rig; 2205 cycles. Average each of 14 physical sensor channels over each cycle; exclude virtual channels. Use only stable, fully healthy cycles for reference, holding back half of them and evaluating all nonreference cycles. This is a condition-screening partition, not a prospective temporal split: some evaluation cycles may precede reference cycles in the archive. Exclude unstable cycle labels from scoring. The engine still receives all evaluation cycles. Cycle means lose waveform information and compressed evaluation adjacency is artificial. Two consecutive flags are required by the configured detector. No cycle-level metric implies a verified component diagnosis.

## Common limits

Only PCA reconstruction, Isolation Forest and reference-range excursion are scored. All methods use the public engine, with the normal reference split internally into fitting and calibration sets. No parameter tuning on evaluation labels. Both adapters assign synthetic timestamps, a benchmark mode and Good/recorded flags for finite numeric data; original quality/provenance fields are unavailable. These are adapter assumptions, not verified PI metadata. Group-level fault labels are not sensor-specific truth. Source hashes are reported; the hydraulic source archive is not pinned by an upstream revision. Review model eligibility before interpreting missed detections. No real-time latency, PI compression or production accuracy claims.
