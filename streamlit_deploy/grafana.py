"""
Pushes AgentCall metrics to Grafana Cloud.

Two modes, chosen automatically based on env vars:
  1. LOCAL (default, no setup needed): logs to grafana_log.jsonl -- what
     the Continuity Dashboard page reads for the demo out of the box.
  2. GRAFANA CLOUD (real): if GRAFANA_OTLP_ENDPOINT and GRAFANA_OTLP_HEADERS
     are set, ALSO pushes the Integrity Score as a real OTEL metric to your
     Grafana Cloud stack, viewable in an actual Grafana dashboard.

How to get GRAFANA_OTLP_ENDPOINT / GRAFANA_OTLP_HEADERS (verify this path
still matches Grafana's UI when you do it -- their console layout changes):
  1. Grafana Cloud Portal -> your stack -> "Configure" under OpenTelemetry
  2. Generate an API token there if you don't have one
  3. Copy the OTEL_EXPORTER_OTLP_ENDPOINT and OTEL_EXPORTER_OTLP_HEADERS
     values shown -- set them as GRAFANA_OTLP_ENDPOINT and
     GRAFANA_OTLP_HEADERS in your environment (same names, just prefixed)

This covers pushing YOUR OWN metrics into Grafana. It's separate from
having your ADK agent QUERY Grafana as an MCP client -- see README for that.
"""
import json
import os
from datetime import datetime

LOG_PATH = os.path.join(os.path.dirname(__file__), "grafana_log.jsonl")

GRAFANA_OTLP_ENDPOINT = os.environ.get("GRAFANA_OTLP_ENDPOINT")
GRAFANA_OTLP_HEADERS = os.environ.get("GRAFANA_OTLP_HEADERS")  # format: "Authorization=Basic xxxxx"

_integrity_gauge = None
if GRAFANA_OTLP_ENDPOINT and GRAFANA_OTLP_HEADERS:
    try:
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter

        headers = dict(
            item.split("=", 1) for item in GRAFANA_OTLP_HEADERS.split(",") if "=" in item
        )
        # OTLPMetricExporter does NOT auto-append '/v1/metrics' when you pass
        # `endpoint=` explicitly (it only does that when falling back to the
        # OTEL_EXPORTER_OTLP_ENDPOINT env var internally) -- confirmed by
        # reading the exporter's own source. Append it ourselves or every
        # export 404s.
        metrics_endpoint = GRAFANA_OTLP_ENDPOINT.rstrip("/") + "/v1/metrics"
        exporter = OTLPMetricExporter(endpoint=metrics_endpoint, headers=headers)
        reader = PeriodicExportingMetricReader(exporter, export_interval_millis=5000)
        provider = MeterProvider(
            resource=Resource.create({"service.name": "scriptguard"}),
            metric_readers=[reader],
        )
        meter = provider.get_meter("scriptguard.script_supervisor")
        _integrity_gauge = meter.create_gauge(
            name="scriptguard.integrity_score",
            description="Integrity Score (0-100) per agent call",
        )
        print("[grafana] OTLP export to Grafana Cloud is ACTIVE")
    except Exception as e:
        print(f"[grafana] Could not init OTLP export, falling back to local log only: {e}")
        _integrity_gauge = None


def push_metric(scene_id: int, agent_name: str, integrity_score, verdict_reason, latency_ms: int):
    entry = {
        "timestamp": datetime.utcnow().isoformat(),
        "scene_id": scene_id,
        "agent_name": agent_name,
        "integrity_score": integrity_score,
        "verdict_reason": verdict_reason,
        "latency_ms": latency_ms,
    }
    with open(LOG_PATH, "a") as f:
        f.write(json.dumps(entry) + "\n")

    if _integrity_gauge is not None and integrity_score is not None:
        _integrity_gauge.set(
            integrity_score,
            attributes={
                "scene_id": str(scene_id),
                "agent_name": agent_name,
                "verdict_reason": (verdict_reason or "")[:200],
            },
        )

    return entry


def read_log():
    if not os.path.exists(LOG_PATH):
        return []
    with open(LOG_PATH) as f:
        return [json.loads(line) for line in f if line.strip()]
