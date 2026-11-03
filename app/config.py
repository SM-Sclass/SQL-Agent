import os
from dataclasses import dataclass
from dotenv import load_dotenv


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


@dataclass(frozen=True)
class Settings:
    # transport
    # use .env file for configuration
    load_dotenv()
    grpc_port: int = _int("GRPC_PORT", 50052)
    metrics_port: int = _int("METRICS_PORT", 9100)

    # auth (must match the Go service's JWT config)
    jwt_secret: str = os.environ.get("JWT_SECRET", "")
    jwt_algorithm: str = os.environ.get("JWT_ALGORITHM", "HS256")

    # database: use the dedicated read-only login role (see sql/setup_readonly.sql)
    db_dsn: str = os.environ.get("DB_DSN", "")
    history_db_dsn: str = os.environ.get("HISTORY_DB_DSN", "")
    db_schema: str = os.environ.get("DB_SCHEMA") or "ai_views"
    db_pool_max: int = _int("DB_POOL_MAX", 10)

    # LLM
    gemini_api_key: str = os.environ.get("GEMINI_API_KEY", "")
    model: str = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
    business_timezone: str = os.environ.get("BUSINESS_TZ", "Asia/Kolkata")

    # guardrails
    execution_timeout_s: int = _int("EXECUTION_TIMEOUT_S", 120) # 2 minutes
    max_llm_calls: int = _int("MAX_LLM_CALLS", 5)
    max_repairs: int = _int("MAX_SQL_REPAIRS", 2)
    max_total_tokens: int = _int("MAX_TOTAL_TOKENS", 40000)
    max_question_chars: int = _int("MAX_QUESTION_CHARS", 1000)
    db_statement_timeout_ms: int = _int("DB_STATEMENT_TIMEOUT_MS", 10000)
    max_rows: int = _int("MAX_ROWS", 200)          # returned to client
    llm_rows: int = _int("LLM_ROWS", 50)           # shown to the model for summarising
    max_concurrent_requests: int = _int("MAX_CONCURRENT_REQUESTS", 20)

    otlp_endpoint: str = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "")
    log_level: str = os.environ.get("LOG_LEVEL", "INFO")

    def validate(self) -> None:
        missing = [k for k, v in {"JWT_SECRET": self.jwt_secret, "DB_DSN": self.db_dsn,
                                  "GEMINI_API_KEY": self.gemini_api_key}.items() if not v]
        if missing:
            raise RuntimeError(f"missing required env vars: {', '.join(missing)}")
