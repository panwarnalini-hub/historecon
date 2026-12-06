# v0.4.0 validation evidence

Results below are measured development artifacts, not certified production performance. All metrics are sample-level unless otherwise stated. The detectors remain opt-in. No live PI connection or physical root-cause proof is implied.

## Synthetic reliability

[Phase-two reliability run](https://github.com/panwarnalini-hub/historecon/actions/runs/47671317606), evaluation seeds 611, 722, 833, 944 and 1055. Hybrid profile uses previously selected variants; all seeds share the same synthetic generator.

| Diagnostic | F1 (%) |
|---|---:|
| Seasonal baseline | 100.0 |
| Adaptive flatline | 98.8 |
| Contextual regression | 97.8 |
| PCA | 95.7 |
| Isolation Forest | 89.7 |
| Temporal pattern | 89.7 |
| Sustained deviation | 78.4 |
| Adaptive rate | 66.7 |
| PELT | 66.7 |
| Quality | 100.0 |
| Suspected frozen assessment | 96.1 |

See [reliability](reliability.md) for the scoring protocol. Event matching and retrospective localization are not real-time latency.

## External validation

[PR #18 external workflow](https://github.com/panwarnalini-hub/historecon/actions/runs/47675557676), [Tennessee Eastman artifact](https://github.com/panwarnalini-hub/historecon/actions/runs/47675557676/artifacts/15998349175), [hydraulic artifact](https://github.com/panwarnalini-hub/historecon/actions/runs/47675557676/artifacts/15998717185). These are development snapshots; Actions artifacts expire.

Tennessee Eastman: 500 normal reference samples, 22 continuous channels, normal test run plus 21 fault runs of 960 samples. Fault onset index 160. Data is simulated chemical-process operation, not sensor-specific failure ground truth. Runs 0,1,2,6,11 were previously examined; remaining runs were evaluated after parameters were fixed. Source revision and file hashes are recorded in the artifact.

| Fault | Static PCA F1 % | Isolation Forest F1 % | Calibrated range F1 % | Dynamic PCA F1 % |
|---|---:|---:|---:|---:|
| 1 | 99.9 | 90.3 | 99.9 | 100.0 |
| 2 | 99.4 | 96.9 | 99.2 | 99.5 |
| 3 | 4.6 | 19.1 | 9.9 | 3.7 |
| 4 | 0.7 | 3.4 | 10.2 | 3.0 |
| 5 | 30.3 | 45.7 | 44.7 | 33.5 |
| 6 | 99.7 | 99.9 | 100.0 | 100.0 |
| 7 | 42.4 | 56.0 | 66.2 | 41.4 |
| 8 | 96.6 | 96.2 | 99.2 | 98.4 |
| 9 | 3.2 | 13.8 | 10.1 | 4.6 |
| 10 | 66.4 | 49.6 | 73.8 | 71.7 |
| 11 | 58.6 | 20.2 | 60.1 | 80.7 |
| 12 | 97.0 | 97.8 | 98.5 | 99.2 |
| 13 | 97.6 | 95.4 | 97.4 | 97.6 |
| 14 | 100.0 | 14.8 | 100.0 | 100.0 |
| 15 | 13.7 | 13.7 | 28.1 | 13.1 |
| 16 | 32.9 | 31.4 | 59.2 | 32.0 |
| 17 | 98.1 | 47.4 | 96.4 | 98.7 |
| 18 | 94.6 | 94.9 | 94.9 | 95.0 |
| 19 | 3.9 | 3.2 | 4.4 | 22.9 |
| 20 | 68.0 | 53.9 | 65.5 | 72.7 |
| 21 | 75.1 | 56.2 | 64.3 | 75.4 |

Normal test: static PCA 3/960 false positives; Isolation Forest 21/960; calibrated range 47/960; dynamic PCA 0/960. The earlier observed-range detector had 228/960 false positives ([original run](https://github.com/panwarnalini-hub/historecon/actions/runs/47674188362)). Fault 11 dynamic PCA recall 67.625%, static PCA 41.625%; this is exploratory evidence on a previously inspected case. Several faults remain poorly detected. Dynamic PCA needs sufficient contiguous history; zero observed false positives does not establish a zero false-alarm probability.

UCI hydraulics: downloaded and parsed 2,205 cycles. Fully healthy 21; stable fully healthy 10. No component-stratified experiment met the reference requirement. Status INSUFFICIENT_STRATIFIED_REFERENCE; no hydraulic accuracy claim. See [external validation protocol](external-validation.md) for attribution and dataset assumptions.

## Deployment and safety boundary

- In-memory batch diagnostics; no production-scale throughput or live historian validation.
- No safety-instrumented system, autonomous remediation or confirmed root cause.
- Caller-provided mode, quality, provenance, units and groups require validation.
- Keep proprietary data, webhook URLs and DSNs out of repositories and benchmark artifacts. Use trusted configured webhook destinations; this library is not a sandbox for untrusted URLs.
- Optional dependencies have their own security lifecycle. Passing CI is not a formal security audit.
- Incident envelopes do not imply uninterrupted faults and are not integrated with alert lifecycle delivery.
- PostgreSQL delivery remains at-least-once; one alert writer per stream. See [deployment](deployment.md).
