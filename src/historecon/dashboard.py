"""Dependency-free HTML dashboard for longitudinal model-health records."""

from dataclasses import dataclass
from html import escape
import json
import os


@dataclass(frozen=True)
class DashboardConfig:
    """Thresholds used to surface model-health warnings in the dashboard."""

    calibration_coverage_tolerance: float = 0.05
    rmse_degradation_ratio: float = 1.5
    distribution_shift_runs: int = 3
    recent_runs: int = 10

    def __post_init__(self):
        if not 0 <= self.calibration_coverage_tolerance < 1:
            raise ValueError("calibration_coverage_tolerance must be in [0, 1)")
        if self.rmse_degradation_ratio <= 1:
            raise ValueError("rmse_degradation_ratio must be greater than 1")
        if self.distribution_shift_runs < 1 or self.recent_runs < 2:
            raise ValueError("distribution_shift_runs must be >= 1 and recent_runs >= 2")


def render_dashboard(records, output_path=None, config=None, deliveries=None):
    """Render monitoring snapshots as a self-contained HTML dashboard.

    Returns the HTML string. If output_path is supplied, writes it as UTF-8.
    """
    config = config or DashboardConfig()
    rows = sorted(list(records), key=lambda item: item.get("recorded_at", ""))
    grouped = {}
    for row in rows:
        grouped.setdefault(row.get("model_key") or _model_key(row), []).append(row)

    models = []
    for key, history in grouped.items():
        history = history[-config.recent_runs:]
        latest = history[-1]
        metrics = latest.get("validation_metrics") or {}
        warnings = _warnings(history, config)
        models.append({
            "key": key,
            "tag": latest.get("tag", ""),
            "mode": latest.get("operating_mode_key"),
            "status": latest.get("reliability_status", "UNKNOWN"),
            "recorded_at": latest.get("recorded_at", ""),
            "metrics": metrics,
            "warnings": warnings,
            "history": history,
        })
    models.sort(key=lambda item: (item["status"] != "DISTRIBUTION_SHIFT_SUSPECTED",
                                  item["status"] != "INSUFFICIENT_CALIBRATION",
                                  item["tag"], str(item["mode"])))

    total = len(models)
    shifted = sum(m["status"] == "DISTRIBUTION_SHIFT_SUSPECTED" for m in models)
    insufficient = sum(m["status"] == "INSUFFICIENT_CALIBRATION" for m in models)
    warning_count = sum(bool(m["warnings"]) for m in models)
    cards = "".join(_model_card(model) for model in models) or (
        '<p class="empty">No model-monitor records yet. Run ModelMonitor.record(report) '
        'to populate the dashboard.</p>'
    )
    delivery_rows = list(deliveries or [])
    delivered = sum(item.get("status") == "DELIVERED" for item in delivery_rows)
    failed = sum(item.get("status") == "FAILED" for item in delivery_rows)
    gave_up = sum(item.get("status") == "GAVE_UP" for item in delivery_rows)
    pending = failed
    delivery_table = "".join(_delivery_row(item) for item in delivery_rows[-100:]) or (
        "<tr><td colspan=\"6\">No notification delivery records.</td></tr>"
    )
    transitions = "".join(_transition_row(row) for row in reversed(rows[-100:])) or (
        '<tr><td colspan="5">No reliability transitions recorded.</td></tr>'
    )
    html = _PAGE.replace("{{TOTAL}}", str(total)).replace("{{SHIFTED}}", str(shifted))
    html = html.replace("{{INSUFFICIENT}}", str(insufficient)).replace("{{WARNINGS}}", str(warning_count))
    html = html.replace("{{MODELS}}", cards).replace("{{TRANSITIONS}}", transitions)
    html = html.replace("{{DELIVERED}}", str(delivered)).replace("{{FAILED}}", str(failed))
    html = html.replace("{{GAVE_UP}}", str(gave_up)).replace("{{PENDING}}", str(pending))
    html = html.replace("{{DELIVERY_ROWS}}", delivery_table)
    if output_path is not None:
        path = os.fspath(output_path)
        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8") as stream:
            stream.write(html)
    return html


def _warnings(history, config):
    latest = history[-1]
    metrics = latest.get("validation_metrics") or {}
    warnings = []
    target = metrics.get("prediction_interval_target_coverage")
    coverage = metrics.get("empirical_interval_coverage")
    if target is not None and coverage is not None and coverage < target - config.calibration_coverage_tolerance:
        warnings.append("Empirical interval coverage is below target")
    elif target is not None and coverage is not None and coverage < target:
        warnings.append("Empirical interval coverage is approaching the configured lower tolerance")
    count = metrics.get("calibration_observation_count", 0)
    if metrics.get("prediction_interval_status") != "INSUFFICIENT_CALIBRATION" and count and count < 5:
        warnings.append("Few current observations are available to assess interval coverage")
    if metrics.get("prediction_interval_status") == "INSUFFICIENT_CALIBRATION":
        warnings.append("Prediction interval calibration is unavailable")
    rmse_values = [
        item.get("validation_metrics", {}).get("walk_forward_rmse")
        for item in history
    ]
    rmse_values = [float(value) for value in rmse_values if _finite_number(value) and float(value) >= 0]
    if len(rmse_values) >= 2:
        reference = rmse_values[0]
        if reference > 0 and rmse_values[-1] >= reference * config.rmse_degradation_ratio:
            warnings.append("Walk-forward RMSE has materially increased")
    shifted_runs = 0
    for item in reversed(history):
        if item.get("reliability_status") == "DISTRIBUTION_SHIFT_SUSPECTED":
            shifted_runs += 1
        else:
            break
    if shifted_runs >= config.distribution_shift_runs:
        warnings.append("Distribution shift persisted for {} consecutive runs".format(shifted_runs))
    if latest.get("reliability_status") == "INSUFFICIENT_CALIBRATION":
        warnings.append("Model reliability is blocked by insufficient calibration")
    return warnings


def _model_card(model):
    metrics = model["metrics"]
    status = model["status"]
    warning_html = "".join("<li>{}</li>".format(escape(item)) for item in model["warnings"])
    if not warning_html:
        warning_html = "<li>No configured health warnings</li>"
    history = model["history"]
    rmse = [item.get("validation_metrics", {}).get("walk_forward_rmse") for item in history]
    r2 = [item.get("validation_metrics", {}).get("walk_forward_r_squared") for item in history]
    coverage = [item.get("validation_metrics", {}).get("empirical_interval_coverage") for item in history]
    chart = _sparkline(rmse, "RMSE") + _sparkline(r2, "R²") + _sparkline(coverage, "Coverage")
    mode = model["mode"] if model["mode"] is not None else "Not specified"
    transition = history[-1].get("reliability_transition") or "No transition in latest run"
    return (
        '<section class="model"><div class="model-head"><div><h2>{}</h2>'
        '<p>Mode: {} · Last recorded: {}</p></div><span class="status {}">{}</span></div>'
        '<p class="transition">{}</p><div class="metrics">'
        '<div><small>Walk-forward RMSE</small><strong>{}</strong></div>'
        '<div><small>Walk-forward R²</small><strong>{}</strong></div>'
        '<div><small>Interval coverage</small><strong>{}</strong></div>'
        '<div><small>Mean interval width</small><strong>{}</strong></div></div>'
        '<div class="charts">{}</div><div class="warnings"><b>Health checks</b><ul>{}</ul></div></section>'
    ).format(
        escape(str(model["tag"])), escape(str(mode)), escape(str(model["recorded_at"])),
        _status_class(status), escape(str(status)), escape(str(transition)),
        _fmt(metrics.get("walk_forward_rmse")), _fmt(metrics.get("walk_forward_r_squared")),
        _percent(metrics.get("empirical_interval_coverage")),
        _fmt(metrics.get("mean_interval_width")), chart, warning_html,
    )


def _sparkline(values, label):
    points = [float(value) for value in values if _finite_number(value)]
    if len(points) < 2:
        svg = '<svg viewBox="0 0 220 52" role="img"><text x="8" y="28">Not enough history</text></svg>'
    else:
        low, high = min(points), max(points)
        span = high - low or 1.0
        coords = []
        for index, value in enumerate(points):
            x = 5 + index * 210 / (len(points) - 1)
            y = 43 - ((value - low) / span) * 34
            coords.append("{:.1f},{:.1f}".format(x, y))
        svg = '<svg viewBox="0 0 220 52" role="img"><polyline points="{}" /></svg>'.format(" ".join(coords))
    return '<div class="spark"><small>{}</small>{}</div>'.format(escape(label), svg)


def _delivery_row(item):
    return "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
        escape(str(item.get("event_id", ""))),
        escape(str(item.get("adapter", ""))),
        escape(str(item.get("status", ""))),
        escape(str(item.get("attempts", 0))),
        escape(str(item.get("next_attempt_at") or "—")),
        escape(str(item.get("error") or "—")),
    )


def _transition_row(row):
    transition = row.get("reliability_transition")
    if not transition:
        return ""
    metrics = row.get("validation_metrics") or {}
    return "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
        escape(str(row.get("recorded_at", ""))),
        escape(str(row.get("tag", ""))),
        escape(str(row.get("operating_mode_key") or "Not specified")),
        escape(str(transition)),
        escape(_fmt(metrics.get("walk_forward_rmse"))),
    )


def _status_class(status):
    return {
        "TRUSTWORTHY": "good",
        "WEAK_FIT": "caution",
        "INSUFFICIENT_CALIBRATION": "bad",
        "DISTRIBUTION_SHIFT_SUSPECTED": "bad",
    }.get(status, "neutral")


def _finite_number(value):
    try:
        import math
        return value is not None and not isinstance(value, bool) and math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _fmt(value):
    return "{:.4g}".format(float(value)) if _finite_number(value) else "—"


def _percent(value):
    return "{:.1%}".format(float(value)) if _finite_number(value) else "—"


def _model_key(row):
    return "{}|{}".format(row.get("tag", ""), row.get("operating_mode_key") or "<NO_MODE>")


_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Historecon · Model Health</title>
<style>
:root{color-scheme:light dark;font-family:Inter,ui-sans-serif,system-ui,sans-serif}
body{margin:0;background:Canvas;color:CanvasText}main{max-width:1180px;margin:auto;padding:32px 20px}
h1{margin:0 0 8px;font-size:2rem}h2{font-size:1.1rem;margin:0}p{color:GrayText}
.sub{margin:0 0 24px}.summary{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:24px 0}
.tile,.model{border:1px solid color-mix(in srgb,CanvasText 18%,transparent);border-radius:14px;padding:16px}
.tile small,.metrics small,.spark small{display:block;color:GrayText}.tile strong{font-size:1.8rem}
.models{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:14px}
.model-head{display:flex;justify-content:space-between;gap:12px;align-items:flex-start}.model-head p{font-size:.8rem;margin:6px 0}
.status{font-size:.72rem;padding:5px 8px;border-radius:999px;background:color-mix(in srgb,GrayText 18%,transparent);white-space:nowrap}
.status.good{background:#176b3a;color:white}.status.caution{background:#936000;color:white}.status.bad{background:#a52a2a;color:white}
.transition{font-size:.82rem;margin:12px 0}.metrics{display:grid;grid-template-columns:repeat(2,1fr);gap:10px}
.metrics>div{padding:9px;background:color-mix(in srgb,CanvasText 5%,transparent);border-radius:8px}
.metrics strong{display:block;margin-top:4px}.charts{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:14px 0}
.spark{min-width:0}.spark svg{width:100%;height:48px;overflow:visible}.spark polyline{fill:none;stroke:currentColor;stroke-width:2}
.spark svg text{font-size:10px;fill:GrayText}.warnings{font-size:.85rem}.warnings ul{padding-left:18px;margin:6px 0}
table{width:100%;border-collapse:collapse;font-size:.84rem;margin-top:12px}th,td{text-align:left;padding:10px;border-bottom:1px solid color-mix(in srgb,CanvasText 15%,transparent)}
.empty{padding:20px;border:1px dashed GrayText;border-radius:12px}@media(max-width:650px){.summary{grid-template-columns:repeat(2,1fr)}main{padding:22px 12px}}
</style></head><body><main><h1>Historecon · Model Health</h1>
<p class="sub">Longitudinal reliability, validation and prediction-interval calibration overview.</p>
<div class="summary">
<div class="tile"><small>Models monitored</small><strong>{{TOTAL}}</strong></div>
<div class="tile"><small>Distribution shift suspected</small><strong>{{SHIFTED}}</strong></div>
<div class="tile"><small>Insufficient calibration</small><strong>{{INSUFFICIENT}}</strong></div>
<div class="tile"><small>Models with health warnings</small><strong>{{WARNINGS}}</strong></div>
</div><h2>Model health</h2><div class="models">{{MODELS}}</div>
<h2 style="margin-top:32px">Notification delivery health</h2>
<div class="summary">
<div class="tile"><small>Delivered</small><strong>{{DELIVERED}}</strong></div>
<div class="tile"><small>Failed / retry scheduled</small><strong>{{FAILED}}</strong></div>
<div class="tile"><small>Exhausted retries</small><strong>{{GAVE_UP}}</strong></div>
<div class="tile"><small>Pending retries</small><strong>{{PENDING}}</strong></div>
</div>
<table><thead><tr><th>Event ID</th><th>Adapter</th><th>Status</th><th>Attempts</th><th>Next retry</th><th>Last error</th></tr></thead>
<tbody>{{DELIVERY_ROWS}}</tbody></table>
<h2 style="margin-top:32px">Recent reliability transitions</h2>
<table><thead><tr><th>Recorded</th><th>Tag</th><th>Mode</th><th>Transition</th><th>RMSE</th></tr></thead>
<tbody>{{TRANSITIONS}}</tbody></table>
<p style="font-size:.8rem;margin-top:24px">This dashboard is a snapshot of recorded monitoring data, not a live connection. Warnings are configurable screening heuristics, not proof of equipment faults or model failure.</p>
</main></body></html>"""
