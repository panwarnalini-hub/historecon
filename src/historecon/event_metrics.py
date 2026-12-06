"""Retrospective event metrics with explicit one-to-one matching."""


def intervals(points):
    """Convert sampled coverage into maximal contiguous closed intervals."""
    result = []
    for point in sorted(set(points)):
        if result and point == result[-1][1]+1:
            result[-1] = (result[-1][0], point)
        else:
            result.append((point, point))
    return result


def score_events(actual, predicted, *, boundary=False, tolerance=1, min_iou=0.1):
    """Maximum-cardinality bipartite matching; no multiple credit per event.

    Boundary inputs are individual sample indices, not coverage intervals.
    Interval events qualify by intersection-over-union; boundary events qualify
    by absolute sample offset. Matching is deterministic, not minimum cost.
    """
    if type(tolerance) is not int or tolerance < 0 or not 0 < min_iou <= 1:
        raise ValueError("Invalid event matching parameters")
    truth = [(p,p) for p in sorted(set(actual))] if boundary else intervals(actual)
    alerts = [(p,p) for p in sorted(set(predicted))] if boundary else intervals(predicted)
    adjacency = []
    for a,b in truth:
        edges = []
        for j,(c,d) in enumerate(alerts):
            if boundary:
                offset = abs(a-c)
                if offset <= tolerance:
                    edges.append((offset,j))
            else:
                overlap = max(0,min(b,d)-max(a,c)+1)
                union = b-a+1+d-c+1-overlap
                iou = overlap/union
                if iou >= min_iou:
                    edges.append((-iou,j))
        adjacency.append([j for _,j in sorted(edges)])
    matched = {}
    def augment(i, seen):
        for j in adjacency[i]:
            if j in seen:
                continue
            seen.add(j)
            if j not in matched or augment(matched[j],seen):
                matched[j] = i
                return True
        return False
    for i in range(len(truth)):
        augment(i,set())
    tp = len(matched)
    fp, fn = len(alerts)-tp, len(truth)-tp
    def ratio(a,b):
        return a/b if b else None
    return dict(tp=tp, fp=fp, fn=fn, precision=ratio(tp,tp+fp),
                recall=ratio(tp,tp+fn), f1=ratio(2*tp,2*tp+fp+fn),
                matched_onset_offsets_samples=[alerts[j][0]-truth[i][0] for j,i in sorted(matched.items())],
                matching="boundary_tolerance" if boundary else "interval_iou",
                tolerance_samples=tolerance if boundary else None,
                minimum_iou=None if boundary else min_iou)
