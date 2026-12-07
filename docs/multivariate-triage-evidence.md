# Multivariate triage evidence and limitations

The proposed opt-in tooling makes two things visible: drift inside the historical
reference, and which Forest candidates overlap another detector's evidence. It does
not correct detector accuracy or turn unprioritized candidates into healthy periods.

## Development replay: SKAB

The [SKAB testbed](https://github.com/waico/SKAB) was already examined; this is
development evidence, not a fresh evaluation. Using the original one-to-one,
gap-aware event scoring and unchanged model settings:

| Queue or detector | Event precision | Recall on eligible fragments | Alerts on the normal tail |
| --- | ---: | ---: | ---: |
| PCA | 33.7% | 99.2% | 155 |
| Calibrated range | 33.2% | 99.2% | 214 |
| Isolation Forest | 37.2% | 77.3% | 1 |
| Corroborated priority view | 37.2% | 77.3% | 1 |

Triage selected the same Forest events in this replay. It lowered review volume
relative to the noisy detectors but did not improve on raw Forest. Prioritized
recall is lower than PCA's; the raw findings must remain available. Gap-separated
fragments should not be described as that many independent physical failures.
Several channels also shifted between fit and calibration within the separate
anomaly-free reference. That is evidence of instability to investigate, not
proof of a specific physical cause or that all unmatched alerts came from drift.

## Fresh but partially annotated replay: MetroPT-3

The [MetroPT-3 archive](https://archive.ics.uci.edu/dataset/791/metropt%203%20dataset)
contains four published air-leak report windows, not exhaustive normal labels.
Use February as the only reference, aggregate the seven analog channels by
five-minute medians, and count investigations within the four reported windows.
The Forest and priority view both produced seven investigations and had at
least one in all four windows. This is broad-window coverage only, not evidence
that any particular alert was caused by a leak. Among three non-overlapping
week-earlier comparison windows, PCA produced 30 investigations, Forest and
the priority view both produced one. Those comparison windows are unadjudicated;
these counts are not false-positive rates. Exclude the fourth comparison window
from that count because it overlaps another reported incident. No detector
thresholds were fitted on these four published windows.

Neither study closes the release accuracy gate. Establish representative healthy
references with known operating states and use fresh exhaustively adjudicated
incident and normal windows to test any proposed change to detector accuracy
against a pre-agreed alert budget and recall floor.
