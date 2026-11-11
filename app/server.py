import asyncio
import logging
import time
import uuid

import grpc
from grpc_health.v1 import health_pb2, health_pb2_grpc
from grpc_health.v1._async import HealthServicer as AsyncHealthServicer

from app.gen import sqlagent_pb2 as pb
from app.gen import sqlagent_pb2_grpc as pb_grpc

from .agent import Agent
from .auth import AuthError, PolicyError, authenticate, verify_gateway_contract
from .config import Settings
from .db import Database
from .llm import LLM
from .observability import (
    REQUESTS,
    audit,
    policy_decision_id_var,
    request_id_var,
    setup_logging,
    setup_tracing,
    start_metrics,
    user_var,
)
from .repository import ConversationRepository
from .schema import SchemaProvider

import grpc

from concurrent import futures
from security.mtls import create_server_credentials

log = logging.getLogger("sqlagent")


def to_event(ev: dict, request_id: str) -> pb.QueryEvent:
    k = ev["type"]
    if k == "status":
        return pb.QueryEvent(status=pb.StatusUpdate(stage=ev["stage"], message=ev["message"]))
    if k == "sql":
        return pb.QueryEvent(sql=pb.GeneratedSQL(sql=ev["sql"], attempt=ev["attempt"]))
    if k == "result":
        return pb.QueryEvent(result=pb.ResultSet(
            columns=ev["columns"], 
            rows=[pb.Row(values=r) for r in ev["rows"]],
            row_count=ev["row_count"], 
            truncated=ev["truncated"]))
    if k == "chunk":
        return pb.QueryEvent(answer_chunk=pb.AnswerChunk(text=ev["text"]))
    if k == "final":
        state_facts_pb = None
        raw_facts = ev.get("state_facts")
        if raw_facts:
            raw_res = raw_facts.get("result")
            res_pb = (
                pb.ResultFacts(
                    has_more=bool(raw_res.get("has_more", False)),
                    page_size=int(raw_res.get("page_size", 0)),
                )
                if raw_res is not None
                else None
            )
            state_facts_pb = pb.StateFacts(
                entities=[
                    pb.EntityFact(
                        type=e["type"],
                        display_name=e["display_name"],
                        canonical_id=e["canonical_id"],
                    )
                    for e in (raw_facts.get("entities") or [])
                ],
                filters=raw_facts.get("filters") or {},
                last_result=raw_facts.get("last_result") or [],
                domain=raw_facts.get("domain") or "",
                available_fields=raw_facts.get("available_fields") or [],
                result=res_pb,
            )
        return pb.QueryEvent(final=pb.FinalResponse(
            answer=ev["answer"], 
            sql=ev["sql"], 
            row_count=ev["row_count"],
            usage=pb.Usage(**ev["usage"]), 
            request_id=request_id,
            state_facts=state_facts_pb))
    return pb.QueryEvent(error=pb.ErrorInfo(code=ev["code"], message=ev["message"]))


class SQLAgentServicer(pb_grpc.SQLAgentServicer):
    def __init__(self, s: Settings, agent: Agent):
        self.s, self.agent = s, agent
        self.sem = asyncio.Semaphore(s.max_concurrent_requests)

    async def Query(self, request, context):  # pyright: ignore[reportIncompatibleMethodOverride]
        t0 = time.monotonic()
        rid = (request.request_id if request else "") or uuid.uuid4().hex
        request_id_var.set(rid)
        policy_decision_id_var.set("-")

        try:
            ident = authenticate(context.invocation_metadata(), self.s)
        except AuthError as e:
            REQUESTS.labels("unauthenticated", "-").inc()
            audit(
                log,
                request_id=rid,
                policy_decision_id="-",
                role="-",
                allowed_constraints={},
                selected_views=[],
                repair_attempt=0,
                latency_ms=int((time.monotonic() - t0) * 1000),
                outcome="unauthenticated",
            )
            await context.abort(grpc.StatusCode.UNAUTHENTICATED, str(e))
            return

        user_var.set(ident.user_id)

        try:
            constraints = verify_gateway_contract(ident, request)
        except PolicyError as e:
            REQUESTS.labels("policy_denied", ident.role).inc()
            raw_decision_id = "-"
            if request and hasattr(request, "HasField") and request.HasField("constraints"):
                raw_decision_id = (request.constraints.policy_decision_id or "").strip() or "-"
            elif request and getattr(request, "constraints", None) is not None:
                raw_decision_id = (request.constraints.policy_decision_id or "").strip() or "-"
            policy_decision_id_var.set(raw_decision_id)
            audit(
                log,
                request_id=rid,
                policy_decision_id=raw_decision_id,
                role=ident.role,
                allowed_constraints={},
                selected_views=[],
                repair_attempt=0,
                latency_ms=int((time.monotonic() - t0) * 1000),
                outcome="policy_denied",
            )
            await context.abort(grpc.StatusCode.PERMISSION_DENIED, str(e))
            return

        policy_decision_id_var.set(constraints.policy_decision_id)

        q = request.question.strip()
        if not q or len(q) > self.s.max_question_chars:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT,
                                f"question must be 1-{self.s.max_question_chars} characters")
            return
        if self.sem.locked():
            await context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "server busy, retry shortly")
            return
        cid = (getattr(request, "conversation_id", "") or "").strip() or None
        orig_q = (getattr(request, "original_query", "") or "").strip() or None
        if orig_q and len(orig_q) > self.s.max_question_chars:
            orig_q = orig_q[: self.s.max_question_chars]    
        has_ctx = (
            request.HasField("context")
            if hasattr(request, "HasField")
            else getattr(request, "context", None) is not None
        )
        req_ctx = request.context if has_ctx else None
        async with self.sem:
            async for ev in self.agent.run(
                ident,
                q,
                rid,
                constraints,
                conversation_id=cid,
                original_query=orig_q,
                context=req_ctx,
            ):
                yield to_event(ev, rid)


async def serve():
    s = Settings()
    s.validate()
    log = setup_logging(s.log_level)
    tracer = setup_tracing(s.otlp_endpoint)
    start_metrics(s.metrics_port)

    db = Database(s)
    await db.start()
    conversation_repo = (
        await ConversationRepository.create(s.history_db_dsn, s.db_pool_max)
        if s.history_db_dsn
        else ConversationRepository(db.pool)
    )
    agent = Agent(
        s,
        db,
        LLM(s.gemini_api_key, s.model),
        SchemaProvider(db),
        tracer,
        conversation_repo=conversation_repo,
    )

    server = grpc.aio.server(options=[("grpc.max_receive_message_length", 1 << 20)])
    pb_grpc.add_SQLAgentServicer_to_server(SQLAgentServicer(s, agent), server)
    hs = AsyncHealthServicer()
    health_pb2_grpc.add_HealthServicer_to_server(hs, server)
    await hs.set("", health_pb2.HealthCheckResponse.SERVING)
    credentials = create_server_credentials()
    server.add_secure_port(f"0.0.0.0:{s.grpc_port}", credentials)

    # server.add_insecure_port(f"[::]:{s.grpc_port}")  # terminate TLS/mTLS at mesh or use add_secure_port
    await server.start()
    log.info("sql-agent listening", extra={"fields": {"port": s.grpc_port}})
    try:
        await server.wait_for_termination()
    finally:
        await server.stop(10)
        if s.history_db_dsn:
            await conversation_repo.close()
        await db.close()


if __name__ == "__main__":
    asyncio.run(serve())
