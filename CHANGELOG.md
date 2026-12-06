# Changelog

## Unreleased

- Add optional AVEVA PI investigation profile with ranked, evidence-labelled troubleshooting hypotheses and caller-supplied tag context. Detection remains unchanged.


## 0.2.0 (planned)

Initial public beta.

- Historian-neutral data-quality and signal diagnostics with evidence and suggested investigation ownership.
- Historical median/MAD baselines with operating-mode and load conditioning.
- Optional regression diagnostics with chronological validation, load-local screening intervals and model-health monitoring.
- Persistent alert lifecycle, webhook/Slack/Teams adapters, retries and HTML health reports.
- Optional PostgreSQL persistence with per-delivery transaction claims for competing notification workers, environment settings, structured logging and deployment examples.
- Package metadata, build verification and trusted-publishing workflow.

Limitations: single alert writer per stream; JSONL dispatchers are single-process, at-least-once delivery, in-memory diagnostic processing, evolving beta APIs. Findings require domain validation and are not process safety decisions.
