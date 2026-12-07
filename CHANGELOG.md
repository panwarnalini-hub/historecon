# Changelog

## Unreleased

## 1.0.0

- Establish the documented public Python API and compatibility policy.
- Ship provenance-aware diagnostics, configurable investigation playbooks, and an independent incident evaluation API.
- Include bounded batch execution with checkpoint recovery, engineer-reviewed incident lifecycle and persistence, and aggregate operational metrics.
- Include opt-in historical reference drift and corroborated alert triage while preserving original findings.
- Document the difference between API stability and diagnostic validation. Findings warrant review; they do not establish physical root cause.

## 1.0.0rc1

Pre-release for controlled evaluation, not a stable release. A flat interpolated
series alone cannot confirm a frozen sensor. Independent diagnostic validation
and site-specific acceptance remain open. Keep all site data and detailed
results in the authorized environment.

- Add opt-in reference drift review and corroborated multivariate triage.

- Add operating-context evidence and explicit quality safeguards for optional detectors.
- Add timestamp-based incident evaluation and configurable investigation playbooks.
- Optimize status correlation and add a reproducible scale-profiling CLI.
- Add bounded sequential batch diagnostics, checkpoints, resume, and partial-run reporting.
- Add engineer-reviewed diagnostic incident decisions with transactional local SQLite storage.
- Add optional aggregate batch and incident telemetry and document the proposed 1.0 API.
- Document the evidence gates for a future stable 1.0 release; no readiness or site approval is implied.

## 0.4.0

- Add external dataset validation for all 21 Tennessee Eastman process faults and the UCI hydraulic condition dataset, with explicit insufficient-reference reporting.
- Add experimental lagged Dynamic PCA and optional held-out calibrated range screening. Existing defaults remain unchanged.
- Document benchmark results, source attribution, deployment boundaries and known limitations.

- Add opt-in context-safe incident envelopes retaining supported intervals and unflagged gaps, plus eight industrial-style synthetic stress scenarios and CI result artifacts.

- Add optional phase-conditioned robust baseline and residual rate diagnostics, one-to-one interval and boundary event scoring, and a fixed hybrid profile evaluated on fresh synthetic seeds.

- Add opt-in conservative flatline and pattern screening, principal-coordinate Isolation Forest, phase-conditioned sequential statistics, and paired multi-seed synthetic evaluation.

- Add reproducible synthetic benchmark CLI with labelled scenario metrics, retrospective localization offsets, end-to-end runtime, traced Python allocation and a full optional-backend CI artifact.

- Add opt-in evidence-linked sensor health assessments with overlapping detector families, scope and context matching, source-quality conflict checks, metadata qualifications and bounded comparisons.

- Add optional STUMPY historical AB-join pattern screening with disjoint reference/calibration samples, cadence and provenance safeguards, nearest historical match evidence and bounded work.

- Add optional PCA reconstruction-error and Isolation Forest sensor-group screening with chronological calibration, standardized inputs, sustained anomaly grouping, and separate historical range-excursion screening.

- Add learned historical low-variability screening and optional multivariate linear regression with chronological calibration, validation gating and predictor-range checks.

- Add opt-in historical rate quantiles, robust-scale EWMA/CUSUM screening, optional Ruptures PELT change points and explicit paired-tag Pearson correlation comparisons with chronological reference and provenance safeguards.

- Add opt-in cadence-aware quality incident consolidation, per-tag diagnostic eligibility, and explicitly interpolated flatline screening.
- Preserve sampled onset/recovery boundaries and earlier good recorded numeric evidence without asserting continuous failure.
- Extend PI investigation guidance to new finding types.


## 0.3.0

- Add optional AVEVA PI investigation profile with ranked, evidence-labelled troubleshooting hypotheses and caller-supplied tag context. Detection remains unchanged.
- Rank PI point, AF mapping, acquisition, access and process investigation hypotheses using supplied context.
- Add synthetic integration examples and tests for optional enrichment, evidence boundaries and compatibility.
- Validate installed package versions dynamically in CI.

Limitations: the PI profile is a rule-based investigation playbook, not a live PI integration or confirmed root-cause engine; validation against live PI environments remains outstanding.


## 0.2.0

Initial public beta.

- Historian-neutral data-quality and signal diagnostics with evidence and suggested investigation ownership.
- Historical median/MAD baselines with operating-mode and load conditioning.
- Optional regression diagnostics with chronological validation, load-local screening intervals and model-health monitoring.
- Persistent alert lifecycle, webhook/Slack/Teams adapters, retries and HTML health reports.
- Optional PostgreSQL persistence with per-delivery transaction claims for competing notification workers, environment settings, structured logging and deployment examples.
- Package metadata, build verification and trusted-publishing workflow.

Limitations: single alert writer per stream; JSONL dispatchers are single-process, at-least-once delivery, in-memory diagnostic processing, evolving beta APIs. Findings require domain validation and are not process safety decisions.
