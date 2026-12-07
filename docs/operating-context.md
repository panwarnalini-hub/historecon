# Operating-context intelligence

Use verified, caller-defined operating modes to annotate flatline candidates. This is optional and never suppresses findings, changes severity/confidence, or asserts normal operation.

```python
from historecon.operating_context import OperatingContextPolicy
report = engine.analyze(data, operating_context={
    "sensor-a": OperatingContextPolicy(expected_stable_modes=("STOPPED",), running_modes=("RUNNING",))
})
```

Only unique, explicitly good observations with supplied modes count. Mixed, missing or unclassified modes are reported conservatively. Expected stability is plausible, not established; even a running process may legitimately have a stable signal. Mode evidence covers supplied observations, not unobserved intervals. Policies are tag-specific and must be verified independently. No operating modes are inferred from values or names.
