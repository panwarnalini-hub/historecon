# External dataset validation

Run explicitly from a checkout with the optional ML dependencies:

```bash
pip install -e ".[ml]"
python -m historecon.external_benchmark --dataset both --output external-results.json
```

Sources are downloaded to .external-data by default; keep raw files out of source control. The workflow publishes metrics, not raw datasets.

## Tennessee Eastman

Source: https://github.com/camaramm/tennessee-eastman-profBraatz (pinned commit 0643318858ce7c87292bd59820b459e12a13d009). Credit: Downs and Vogel; Russell, Chiang and Braatz; University of Illinois copyright 1998–2002. See upstream README and LICENSE. The benchmark uses external files without redistributing them. This is simulated process data, not a physical historian. Normal d00.dat (500 by 52 after orientation correction) is the only training run. Evaluate normal d00_te and all 21 fault runs, each 960 samples, with zero-based fault onset index 160. Select the first 22 continuous measurements with nonzero normal training variance. Sampling interval is three minutes. No evaluation labels enter the diagnostic engine.

## Hydraulic systems

Source: Helwig, N., Pignanelli, E., and Schütze, A. (2015). Condition monitoring of hydraulic systems [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CW21. CC BY 4.0. Experimental hydraulic test rig; 2205 cycles. Average each of 14 physical sensor channels over each cycle; exclude virtual channels. The initial whole-rig normal reference was insufficient. Report that limitation explicitly. For component-specific experiments, hold the other three component condition labels fixed, use stable target-optimal cycles only as the reference, and reserve the last quarter of those cycles plus target-degraded cycles within the same stratum for evaluation. Require at least 40 eligible target-optimal cycles and enough fit/calibration support, and cap features in fixed channel order using reference size and training variance only. Other components may be degraded. This is a label-assisted context-stratified screening experiment, not a prospective or blind deployment test. Strata use ground-truth context and must not be interpreted as a globally healthy rig. Component experiments may reuse cycles; no pooled independent accuracy claim. Cycle means lose waveform information and compressed evaluation adjacency is artificial. Two consecutive flags are required by the configured detector. No cycle-level metric implies a verified component diagnosis.

## Common limits

PCA reconstruction, Isolation Forest and calibrated reference-range excursions are scored. Tennessee Eastman also evaluates experimental two-lag dynamic PCA with train-only fitting and separate historical calibration. Fault 11 is a random reactor cooling-water inlet temperature disturbance according to upstream documentation; dynamic PCA is a hypothesis for improving detection, not a verified improvement. Runs 0, 1, 2, 6 and 11 have previously been examined; the other 17 fault runs are newly evaluated with fixed settings. Calibrated range scores use the maximum standardized excess over training extrema, calibrated on held-out normal reference at quantile 0.99. Original detector defaults remain unchanged. All methods use the public engine, with the normal reference split internally into fitting and calibration sets. No parameter tuning on evaluation labels. Both adapters assign synthetic timestamps, a benchmark mode and Good/recorded flags for finite numeric data; original quality/provenance fields are unavailable. These are adapter assumptions, not verified PI metadata. Group-level fault labels are not sensor-specific truth. Source hashes are reported; the hydraulic source archive is not pinned by an upstream revision. Review model eligibility before interpreting missed detections. No real-time latency, PI compression or production accuracy claims.
