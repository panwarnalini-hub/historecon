# Source-aware diagnostic intelligence

Available in development; not part of published 0.2.0. The optional AVEVA PI investigation profile adds ranked investigation hypotheses to existing diagnostic findings. It requires no PI SDK, credentials or network access. It does not establish root cause or perform remediation.

## Example (synthetic)

```python
from historecon import DiagnosticEngine, AvevaPIProfile, TagContext

rows = [
    {"tag": "PUMP_101", "timestamp": "2026-01-01T00:00:00Z",
     "value": None, "status": "Bad Input"},
]
context = {
    "PUMP_101": TagContext(
        pi_point="SYNTHETIC_POINT",
        af_attribute="SYNTHETIC_ATTRIBUTE",
        mapping_valid=False,  # independently verified by the caller
    )
}
report = DiagnosticEngine().analyze(
    rows, investigation_profile=AvevaPIProfile(), tag_context=context
)
for finding in report.findings:
    for hypothesis in finding.evidence.get("source_intelligence", {}).get("hypotheses", []):
        print(hypothesis["code"], hypothesis["owner"], hypothesis["action"])
```

Unknown context must remain None. Supply false only for independently verified negative checks, not missing metadata. A missing context record is not evidence of a fault. The profile does not fetch or validate mappings, permissions, point existence or interface health. Identifiers are not copied into hypothesis outputs. Avoid supplying confidential identifiers to public examples.

## Ranking and interpretation

- Verified negative checks rank ahead of generic checks.
- Shared interface evidence requires the same known caller-supplied interface for all affected tags; temporal coincidence alone is not proof.
- Last-known-good availability is limited to explicitly good recorded observations strictly before the incident in the current input window.
- Flatlines are checked against process stability, compression and source instrumentation, not automatically labelled sensor failures.
- Scores are heuristic investigation priorities, not probabilities. Original action is retained in evidence, and detection type, severity, confidence, owner and finding ID remain unchanged.

The existing StatusProfile config still controls status classification. Verify actual status labels and quality semantics for your source. This investigation profile does not add or guess digital state mappings.

## Extending

Implement an InvestigationProfile with a name and investigate(finding, contexts, observations, config) method returning a list of InvestigationHypothesis objects in priority order. The observation index supports last_good(tag, before) and window(tag, first, last). Without a profile, output is unchanged.

This is a platform-specific troubleshooting playbook based on general historian concepts, not an AVEVA-certified integration. Validate against representative data and source configuration before operational use.
