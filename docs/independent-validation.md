# Independent incident validation

This timestamp-based evaluation API complements the existing sample-index metrics and external benchmark runners. It scores saved findings against independent, exhaustively adjudicated labels. No model is trained or tuned by this API.

```python
from historecon.validation import EvaluationWindow, LabelledIncident, evaluate_incidents

metrics = evaluate_incidents(labels, report.findings, windows,
    dataset_id="held-out-study", dataset_sha256=verified_dataset_hash,
    protocol_id="frozen-evaluation-v1")
```

Declare non-overlapping, non-touching windows by exact diagnostic type and tag group, with timezone-aware start/end. Include representative normal periods and explicitly mark ineligible windows based on execution and data completeness. Map adjudicated labels to detector types before evaluating; do not reinterpret labels after seeing findings. All labels must fit inside a declared window. Findings outside or crossing window boundaries are returned unscored; inspect their burden separately. Match interval events by temporal IoU and point events by tolerance, never matching point events to interval events. Matching maximizes one-to-one cardinality, not timing accuracy. Duplicate identical findings count once; conflicting IDs are rejected.

Report conditional precision, recall and F1, recall including abstained labels, scope-time abstention fraction, signed retrospective onset/end errors, false alerts per diagnostic-tag-day and the excluded findings. No specificity or false-positive rate is inferred from event counts; use independently labelled sampled normal/abnormal exposure for sample-level metrics. The same tag time may contribute to different diagnostic scopes. End error is not verified recovery and onset error is not online detection latency; a prospective replay with actual detection timestamps is needed for those claims.

Freeze configuration and matching settings before reviewing held-out labels. Record dataset provenance, adjudicator independence, exclusions, policy version, engine version and source hash in the study manifest. The API records caller-provided dataset hash and protocol ID plus deterministic evaluation-input hash; it does not independently certify them. Test on unseen independent incidents and normal periods before asserting production accuracy. Synthetic regression cases are implementation checks only.
