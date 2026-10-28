import contextvars
import json
import logging
import sys
import time

from prometheus_client import Counter, Histogram, start_http_server

request_id_var = contextvars.ContextVar("request_id", default="-")
user_var = contextvars.ContextVar("user", default="-")
policy_decision_id_var = contextvars.ContextVar("policy_decision_id", default="-")

ALLOWED_AUDIT_FIELDS = frozenset({
    "request_id",
    "policy_decision_id",
    "role",
    "allowed_constraints",
    "selected_views",
    "repair_attempt",
    "latency_ms",
    "outcome",
})

REQUESTS = Counter("sqlagent_requests_total", "Requests by outcome", ["outcome", "role"])
LLM_CALLS = Counter("sqlagent_llm_calls_total", "LLM calls", ["purpose"])
TOKENS = Counter("sqlagent_tokens_total", "Tokens used", ["direction"])
SQL_REJECTED = Counter("sqlagent_sql_rejected_total", "SQL blocked by validator")
SQL_DB_ERRORS = Counter("sqlagent_sql_db_errors_total", "DB errors on generated SQL")
GUARDRAIL = Counter("sqlagent_guardrail_trips_total", "Guardrail trips", ["kind"])
LATENCY = Histogram("sqlagent_request_seconds", "End-to-end latency",
                    buckets=(0.5, 1, 2, 4, 8, 15, 30, 60))
DB_LATENCY = Histogram("sqlagent_db_seconds", "SQL execution latency",
                       buckets=(0.01, 0.05, 0.1, 0.5, 1, 2, 5, 10))


class JsonFormatter(logging.Formatter):
    def format(self, record):
        base = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)),
            "level": record.levelname,
            "msg": record.getMessage(),
            "request_id": request_id_var.get(),
            "policy_decision_id": policy_decision_id_var.get(),
        }
        extra = getattr(record, "fields", None)
        if extra:
            base.update(extra)
        return json.dumps(base, default=str)


def setup_logging(level: str) -> logging.Logger:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(level)
    return logging.getLogger("sqlagent")


def setup_tracing(endpoint: str):
    from opentelemetry import trace
    if endpoint:
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        provider = TracerProvider(resource=Resource.create({"service.name": "sql-agent"}))
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
        trace.set_tracer_provider(provider)
    return trace.get_tracer("sqlagent")


def start_metrics(port: int):
    start_http_server(port)


def audit(log: logging.Logger, **fields):
    """One structured audit line per request: only request ID, policy decision ID,
    role, allowed constraints, selected views, repair attempt, latency, and outcome."""
    safe_fields = {k: v for k, v in fields.items() if k in ALLOWED_AUDIT_FIELDS}
    log.info("audit", extra={"fields": safe_fields})
