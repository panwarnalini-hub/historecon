# Configurable investigation playbooks

Playbooks complement existing source investigation profiles. They attach ranked hypotheses, owners, ordered investigation steps and human-reviewed escalation criteria without changing findings, severity, confidence, identity or original recommended action. No action or notification is executed.

```python
from pathlib import Path
from historecon.playbooks import InvestigationPlaybook, EquipmentContext
book = InvestigationPlaybook.from_json(Path("examples/investigation-playbook.json").read_text())
report = engine.analyze(data, playbook=book, playbook_context={
    "sensor-a": EquipmentContext(equipment_type="pump", sensor_type="pressure")
})
```

Python construction and JSON-compatible dictionaries are supported. YAML users can supply an externally safely parsed mapping to from_dict; no YAML dependency. Schema version 1 requires explicit rule ID, diagnostic types, hypothesis, owner and ordered steps. Optional filters include exact equipment/sensor types (all affected tags must match), exact scalar evidence equality at dotted paths, minimum observed interval duration and affected-tag count. Missing metadata never satisfies a filter; False and zero are distinct. No expressions or arbitrary code are evaluated. Duration is observed interval length, not confirmed failure duration. Rank by descending integer priority then rule ID; priority is not probability. A generic rule can provide fallback guidance. Escalation criteria are human-readable, not automatically evaluated. The configuration hash is attached to matched findings. A bounded rule-check budget aborts without partial annotations. Existing source profiles can run alongside playbooks; operating-context annotations are available for evidence predicates. Example rules are generic starting points requiring local engineering review. Never treat recommendations as authorized equipment actions.
