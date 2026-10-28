# sql-agent — Natural Language → SQL microservice (gRPC)

Standalone Python service. Your Go service (later: the router agent) calls it over gRPC and forwards the
user's verified JWT in the `authorization` metadata header. Server-streaming, so the Go side can relay
status → SQL → rows → answer chunks → final.

## Why this shape (and not an LLM "agent loop with tools")
NL→SQL is a fixed pipeline, so I made it an explicit, bounded state machine instead of a free-roaming agent:

    question → [schema for caller's role] → LLM generates SQL → AST validate → run read-only
             → (on validation/DB error: repair, max N) → LLM summarises rows (streamed) → final

- **Python + google-genai directly** (same Gemini key). No ADK/LangChain/LangGraph needed for one linear
  flow with a repair loop; fewer moving parts, easier to bound cost and latency. Move to LangGraph when you add
  state (your second workflow with memory), not before.
- Your Go tools stay the fast path for the 7 known questions. The router should try them first and send
  everything else here (intent classification you already have can make that decision).

## Security model (defence in depth — never trust the LLM)
1. **Identity**: JWT verified in this service (same secret/claims as Go). Role and user id never come from the request body or the model.
2. **Schema exposure**: the prompt only contains tables the role may query (`app/policy.py`).
3. **AST validation** (`app/sqlguard.py`, sqlglot): single SELECT only; no DML/DDL/INTO/FOR UPDATE; table allowlist
   (CTEs ok); no schema-qualified tables, table functions, or `pg_*`/`set_config`/`current_setting` etc.; result wrapped in `LIMIT`.
4. **Database is the real boundary** (`sql/setup_readonly.sql`): dedicated `ai_readonly` login that can only SELECT from
   `ai_views.*`; read-only transaction; `statement_timeout`; connection limit. Row scoping (manager sees own team,
   fraud visible to manager/admin only) is baked into the views using transaction-local `app.user_id`/`app.role`
   set from the JWT. Unset → no rows. Even if validation had a hole, the caller can't see beyond their scope.
5. **Prompt injection**: question and result rows are labelled untrusted in both prompts; rows never influence
   authorization; summariser has no tools.

## Guardrails
Execution timeout, max LLM calls, total token budget, max SQL repairs, question length cap, row caps (client and LLM),
DB statement timeout, concurrency semaphore (`RESOURCE_EXHAUSTED`), generic user-facing errors (raw DB errors only go back to the model for repair).
All env-configurable (`app/config.py`).

## Observability
- JSON logs with `request_id` + `user`; one `audit` line per request (question, SQL run, outcome, rows, LLM calls, tokens, latency, role).
- Prometheus on `:9100` — requests by outcome/role, LLM calls, tokens, SQL rejected, DB errors, guardrail trips, latency histograms.
- OpenTelemetry spans (`generate_sql`, `execute_sql`) exported when `OTEL_EXPORTER_OTLP_ENDPOINT` is set.
- gRPC health service for k8s/compose probes.
- Next step: persist audits into your existing conversations/turns schema (a small writable role, separate from `ai_readonly`).

## Run
    pip install -r requirements.txt
    python -m grpc_tools.protoc -I proto --python_out=app/gen --grpc_python_out=app/gen --pyi_out=app/gen proto/sqlagent.proto
    psql -f sql/setup_readonly.sql          # adapt to your schema first
    export JWT_SECRET=... DB_DSN=postgresql://ai_readonly:...@host/db GEMINI_API_KEY=...
    python -m app.server
    python -m pytest                         # 24 tests: validator + agent loop (fakes)

## Go side
Generate stubs from `proto/sqlagent.proto` (fix `go_package`). Call with the incoming JWT:

    ctx = metadata.AppendToOutgoingContext(ctx, "authorization", "Bearer "+jwt)
    stream, err := client.Query(ctx, &sqlagentv1.QueryRequest{Question: q, RequestId: reqID})
    for { ev, err := stream.Recv(); ... switch ev.Event.(type) { case *QueryEvent_Final: ...; case *QueryEvent_Error: ... } }

Set a gRPC deadline of ~70s on the router side (service timeout is 60s).

## What you must do before production
1. Fill `app/policy.py`, `app/schema.py` (DESCRIPTIONS, EXAMPLES) and the views in `sql/setup_readonly.sql` with your real schema — table/column names here are placeholders. Good descriptions and 10–20 real example Q→SQL pairs are the biggest accuracy lever.
2. Build an eval set: 30–50 real questions with expected results, run on every prompt/model change. Add negative cases (cross-role access, injection attempts) beside your existing authz tests.
3. Hide sensitive columns (password hashes, tokens, phone numbers) by not exposing them in the views.
4. Transport security: use mTLS or a mesh between router and this service (`add_insecure_port` is for local/dev).
5. Later: conversation memory for follow-ups ("and last month?"), a semantic layer / curated metrics for the ambiguous terms (what counts as a "met booking"), and Gemini model per-stage tuning.
