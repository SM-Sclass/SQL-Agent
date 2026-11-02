import asyncio
import json
import logging
import time
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import patch

import grpc
import jwt
import pytest

from app.agent import Agent
from app.auth import AuthError, Identity, PolicyError, authenticate, verify_gateway_contract
from app.config import Settings
from app.db import Database, DBQueryError
from app.gen import sqlagent_pb2 as pb
from app.llm import LLM, Budget, SQLGen
from app.observability import ALLOWED_AUDIT_FIELDS, JsonFormatter
from app.policy import ValidatedConstraints
from app.repository import (
    ActiveTurn,
    ConversationRepository,
    MessageRole,
    MessageType,
    TurnStatus,
    conversation_title,
)
from app.schema import SchemaProvider
from app.server import SQLAgentServicer


class _DummyLoop(asyncio.AbstractEventLoop):
    def time(self) -> float:
        return time.monotonic()

    def call_at(self, when, callback, *args, context=None):  # pyright: ignore[reportIncompatibleMethodOverride]
        return SimpleNamespace(cancel=lambda: None)  # pyright: ignore[reportReturnType]

    def get_debug(self) -> bool:
        return False


def _run_async(coro):
    """Drive a coroutine to completion synchronously when no real I/O awaits occur,
    with a dummy running loop registered so async_timeout works without socket creation."""
    loop = _DummyLoop()
    asyncio.events._set_running_loop(loop)
    try:
        while True:
            coro.send(None)
    except StopIteration as e:
        return e.value
    finally:
        coro.close()
        asyncio.events._set_running_loop(None)


class FakeLLM(LLM):
    def __init__(self, sqls):
        self.sqls = list(sqls)
        self.prompts = []
        self.systems = []

    async def generate_sql(self, system, prompt, budget: Budget):
        self.systems.append(system)
        self.prompts.append(prompt)
        budget.check()
        budget.add(None, "sql")
        return self.sqls.pop(0)

    async def stream_answer(self, system, prompt, budget: Budget):
        budget.check()
        budget.add(None, "answer")
        yield "There were "
        yield "3."


class FakeDB(Database):
    def __init__(self, fail_first=False):
        self.fail_first, self.calls = fail_first, 0
        self.executed_sqls = []
        self.executed_idents = []
        self.executed_constraints = []

    async def run(self, sql, ident, constraints=None):
        self.calls += 1
        self.executed_sqls.append(sql)
        self.executed_idents.append(ident)
        self.executed_constraints.append(constraints)
        if self.fail_first and self.calls == 1:
            raise DBQueryError('column "x" does not exist')
        return ["n"], [[3]]


class FakeSchema(SchemaProvider):
    def __init__(self):
        self.described_tables = []

    async def describe(self, tables, role=None) -> str:
        self.described_tables.append((tables, role))
        return "TABLE bookings\n  id integer\n  met_status text"


class FakeContext:
    def __init__(self, metadata):
        self._metadata = metadata
        self.aborted_code = None
        self.aborted_details = None

    def invocation_metadata(self):
        return self._metadata

    async def abort(self, code, details):
        self.aborted_code = code
        self.aborted_details = details
        raise grpc.RpcError(f"{code}: {details}")


TRACER = SimpleNamespace(start_as_current_span=lambda n: __import__("contextlib").nullcontext())
IDENT = Identity("7", "manager")
DEFAULT_CONSTRAINTS = ValidatedConstraints(
    allowed_domains=frozenset({"booking"}),
    allowed_operations=frozenset({"read", "aggregate"}),
    scope="team",
    policy_decision_id="pol-dec-123",
)


def make_jwt(secret: str, user_id: int = 7, role: str = "manager") -> str:
    return jwt.encode(
        {"userId": user_id, "role": role, "exp": int(time.time()) + 3600},
        secret,
        algorithm="HS256",
    )


def collect(
    llm: LLM,
    db: Database,
    ident: Identity = IDENT,
    constraints: ValidatedConstraints | None = DEFAULT_CONSTRAINTS,
    schema: SchemaProvider | None = None,
):
    agent = Agent(Settings(), db, llm, schema or FakeSchema(), TRACER)

    async def go():
        return [e async for e in agent.run(ident, "how many?", "r1", constraints)]

    return _run_async(go())


def collect_servicer(servicer, request, context):
    async def go():
        out = []
        async for ev in servicer.Query(request, context):
            out.append(ev)
        return out

    return _run_async(go())


def test_happy_path_ends_with_final():
    db = FakeDB()
    evs = collect(FakeLLM([SQLGen(can_answer=True, sql="SELECT count(*) AS n FROM bookings")]), db)
    assert evs[-1]["type"] == "final" and evs[-1]["answer"] == "There were 3."
    assert evs[-1]["usage"]["llm_calls"] == 2
    assert db.calls == 1
    assert "ai_views.bookings" in db.executed_sqls[0]
    assert db.executed_sqls[0].endswith("LIMIT 200")


def test_repair_after_db_error():
    llm = FakeLLM([
        SQLGen(can_answer=True, sql="SELECT id FROM bookings"),
        SQLGen(can_answer=True, sql="SELECT count(*) AS n FROM bookings"),
    ])
    evs = collect(llm, FakeDB(fail_first=True))
    assert evs[-1]["type"] == "final"
    assert [e["attempt"] for e in evs if e["type"] == "sql"] == [1, 2]


def test_unauthorized_table_never_reaches_db():
    db = FakeDB()
    llm = FakeLLM([SQLGen(can_answer=True, sql="SELECT * FROM hiring_candidates")] * 3)
    evs = collect(llm, db)  # manager role may not read hiring_candidates
    assert evs[-1]["type"] == "error" and db.calls == 0


def test_unanswerable_is_graceful():
    evs = collect(FakeLLM([SQLGen(can_answer=False, reason="no such data")]), FakeDB())
    assert evs[-1]["type"] == "final" and evs[-1]["sql"] == ""


def test_missing_constraints_rejected_fail_closed():
    s = Settings(jwt_secret="test-secret-key-at-least-32-bytes-long")
    token = make_jwt(s.jwt_secret, user_id=7, role="manager")
    db = FakeDB()
    llm = FakeLLM([SQLGen(can_answer=True, sql="SELECT count(*) AS n FROM bookings")])
    servicer = SQLAgentServicer(s, Agent(s, db, llm, FakeSchema(), TRACER))

    # Case 1: Missing PolicyConstraints message altogether
    req_no_constraints = pb.QueryRequest(
        question="how many bookings?",
        request_id="req-missing-1",
        claims=pb.VerifiedClaims(user_id=7, role="manager"),
    )
    ctx1 = FakeContext([("authorization", f"Bearer {token}")])
    with pytest.raises(grpc.RpcError):
        collect_servicer(servicer, req_no_constraints, ctx1)
    assert ctx1.aborted_code == grpc.StatusCode.PERMISSION_DENIED
    assert db.calls == 0

    # Case 2: PolicyConstraints present but empty fields (e.g. empty allowed_domains or policy_decision_id)
    req_empty_fields = pb.QueryRequest(
        question="how many bookings?",
        request_id="req-missing-2",
        claims=pb.VerifiedClaims(user_id=7, role="manager"),
        constraints=pb.PolicyConstraints(
            allowed_domains=[],
            allowed_operations=["read"],
            scope="team",
            policy_decision_id="",
        ),
    )
    ctx2 = FakeContext([("authorization", f"Bearer {token}")])
    with pytest.raises(grpc.RpcError):
        collect_servicer(servicer, req_empty_fields, ctx2)
    assert ctx2.aborted_code == grpc.StatusCode.PERMISSION_DENIED
    assert db.calls == 0

    # Case 3: Agent.run called directly without constraints fails closed
    evs = collect(llm, db, constraints=None)
    assert evs[-1]["type"] == "error"
    assert evs[-1]["code"] == "PERMISSION_DENIED"
    assert db.calls == 0


def test_jwt_request_identity_mismatch_rejected():
    s = Settings(jwt_secret="test-secret-key-at-least-32-bytes-long")
    token = make_jwt(s.jwt_secret, user_id=7, role="manager")
    db = FakeDB()
    llm = FakeLLM([SQLGen(can_answer=True, sql="SELECT count(*) AS n FROM bookings")])
    servicer = SQLAgentServicer(s, Agent(s, db, llm, FakeSchema(), TRACER))

    # Mismatched user_id (JWT has 7, request claims has 99)
    req_wrong_user = pb.QueryRequest(
        question="how many bookings?",
        request_id="req-mismatch-user",
        claims=pb.VerifiedClaims(user_id=99, role="manager"),
        constraints=pb.PolicyConstraints(
            allowed_domains=["booking"],
            allowed_operations=["read"],
            scope="team",
            policy_decision_id="dec-1",
        ),
    )
    ctx_user = FakeContext([("authorization", f"Bearer {token}")])
    with pytest.raises(grpc.RpcError):
        collect_servicer(servicer, req_wrong_user, ctx_user)
    assert ctx_user.aborted_code == grpc.StatusCode.PERMISSION_DENIED
    assert db.calls == 0

    # Mismatched role (JWT has manager, request claims has admin)
    req_wrong_role = pb.QueryRequest(
        question="how many bookings?",
        request_id="req-mismatch-role",
        claims=pb.VerifiedClaims(user_id=7, role="admin"),
        constraints=pb.PolicyConstraints(
            allowed_domains=["booking"],
            allowed_operations=["read"],
            scope="team",
            policy_decision_id="dec-1",
        ),
    )
    ctx_role = FakeContext([("authorization", f"Bearer {token}")])
    with pytest.raises(grpc.RpcError):
        collect_servicer(servicer, req_wrong_role, ctx_role)
    assert ctx_role.aborted_code == grpc.StatusCode.PERMISSION_DENIED
    assert db.calls == 0


def test_policy_denied_domain_rejected():
    s = Settings(jwt_secret="test-secret-key-at-least-32-bytes-long")
    # 1. Gateway sends domain not allowed for role (e.g. tl with hiring domain)
    tl_token = make_jwt(s.jwt_secret, user_id=12, role="tl")
    tl_ident = authenticate([("authorization", f"Bearer {tl_token}")], s)
    req_forbidden_domain = pb.QueryRequest(
        question="show assessments",
        request_id="req-domain-1",
        claims=pb.VerifiedClaims(user_id=12, role="tl"),
        constraints=pb.PolicyConstraints(
            allowed_domains=["hiring"],
            allowed_operations=["read"],
            scope="team",
            policy_decision_id="dec-tl-1",
        ),
    )
    with pytest.raises(PolicyError):
        verify_gateway_contract(tl_ident, req_forbidden_domain)

    # 2. Manager has both booking and hr in ROLE_TABLES, but gateway constraints restrict to booking only.
    # Querying an hr view (attendance / tmes) must be rejected before hitting the DB.
    db = FakeDB()
    llm = FakeLLM([
        SQLGen(can_answer=True, sql="SELECT count(*) FROM attendance"),
        SQLGen(can_answer=True, sql="SELECT total_sales FROM tmes"),
        SQLGen(can_answer=True, sql="SELECT count(*) FROM attendance"),
    ])
    booking_only_constraints = ValidatedConstraints(
        allowed_domains=frozenset({"booking"}),
        allowed_operations=frozenset({"read"}),
        scope="team",
        policy_decision_id="dec-mgr-booking-only",
    )
    evs = collect(llm, db, ident=IDENT, constraints=booking_only_constraints)
    assert evs[-1]["type"] == "error"
    assert evs[-1]["code"] == "SQL_GENERATION_FAILED"
    assert db.calls == 0


def test_constraints_survive_repair_iterations():
    db = FakeDB(fail_first=False)
    # Attempt 1: tries to access 'attendance' (hr domain, denied by booking-only constraints) -> rejected by validator
    # Attempt 2: tries to select disallowed column 'password' from users -> rejected by validator
    # Attempt 3: valid query on 'bookings' (booking domain) -> succeeds
    llm = FakeLLM([
        SQLGen(can_answer=True, sql="SELECT count(*) FROM attendance"),
        SQLGen(can_answer=True, sql="SELECT password FROM users"),
        SQLGen(can_answer=True, sql="SELECT count(*) AS n FROM bookings WHERE met_status = 'met'"),
    ])
    booking_constraints = ValidatedConstraints(
        allowed_domains=frozenset({"booking"}),
        allowed_operations=frozenset({"read", "aggregate"}),
        scope="team",
        policy_decision_id="dec-repair-survive",
    )
    evs = collect(llm, db, ident=IDENT, constraints=booking_constraints)
    assert evs[-1]["type"] == "final"
    assert [e["attempt"] for e in evs if e["type"] == "sql"] == [1, 2, 3]
    assert db.calls == 1
    assert db.executed_constraints[0] == booking_constraints
    assert "ai_views.bookings" in db.executed_sqls[0]
    # Verify repair prompts carried the constraints across iterations
    assert "Allowed domains: booking" in llm.prompts[1]
    assert "Allowed scope: team" in llm.prompts[2]


def test_valid_scoped_query_execution_and_audit_logging(caplog):
    s = Settings(
        jwt_secret="test-secret-key-at-least-32-bytes-long",
        db_schema="ai_views",
        max_rows=50,
        db_statement_timeout_ms=5000,
    )
    token = make_jwt(s.jwt_secret, user_id=7, role="manager")

    # Verify Database.run executes inside read-only txn with set_config for timeout, user_id, role, search_path
    executed_calls = []

    class FakeConn:
        def transaction(self, readonly=False):
            executed_calls.append(("txn", readonly))

            class _TxnCtx:
                async def __aenter__(self):
                    return self

                async def __aexit__(self, *exc):
                    return False

            return _TxnCtx()

        async def execute(self, query, *args):
            executed_calls.append(("execute", query, args))

        async def fetch(self, query):
            executed_calls.append(("fetch", query))
            return [{"met_bookings": 5}]

    class FakePool:
        def acquire(self):
            class _AcquireCtx:
                async def __aenter__(self):
                    return FakeConn()

                async def __aexit__(self, *exc):
                    return False

            return _AcquireCtx()

    real_db = Database(s)
    real_db.pool = cast(Any, FakePool())

    llm = FakeLLM([
        SQLGen(
            can_answer=True,
            sql="SELECT count(*) AS met_bookings FROM bookings WHERE met_status = 'met'",
        )
    ])
    servicer = SQLAgentServicer(s, Agent(s, real_db, llm, FakeSchema(), TRACER))
    req = pb.QueryRequest(
        question="How many met bookings?",
        request_id="req-valid-scoped-1",
        claims=pb.VerifiedClaims(user_id=7, role="manager"),
        constraints=pb.PolicyConstraints(
            allowed_domains=["booking"],
            allowed_operations=["read", "aggregate"],
            scope="team",
            policy_decision_id="pol-dec-valid-99",
        ),
    )
    ctx = FakeContext([("authorization", f"Bearer {token}")])

    with caplog.at_level(logging.INFO, logger="sqlagent"):
        events = collect_servicer(servicer, req, ctx)

    assert events[-1].HasField("final")
    assert events[-1].final.request_id == "req-valid-scoped-1"
    assert events[-1].final.row_count == 1

    # Check DB interactions: read-only transaction, set_config, and scoped ai_views.* SQL with LIMIT
    assert ("txn", True) in executed_calls
    exec_step = next(c for c in executed_calls if c[0] == "execute")
    assert exec_step[2] == ("5000", "7", "manager", "ai_views")
    fetch_step = next(c for c in executed_calls if c[0] == "fetch")
    assert "ai_views.bookings" in fetch_step[1]
    assert fetch_step[1].endswith("LIMIT 50")

    # Verify audit log contains ONLY permitted fields and never leaks JWT or raw results
    audit_records = [r for r in caplog.records if r.getMessage() == "audit"]
    assert len(audit_records) == 1
    fields = getattr(audit_records[0], "fields", {})
    assert set(fields.keys()) <= ALLOWED_AUDIT_FIELDS
    assert fields["request_id"] == "req-valid-scoped-1"
    assert fields["policy_decision_id"] == "pol-dec-valid-99"
    assert fields["role"] == "manager"
    assert fields["selected_views"] == ["bookings"]
    assert fields["repair_attempt"] == 0
    assert fields["outcome"] == "ok"
    formatted = JsonFormatter().format(audit_records[0])
    assert token not in formatted
    assert "There were 3." not in formatted

    # Verify LLM call, SQL generation, SQL execution, and token usage logs
    msgs = [r.getMessage() for r in caplog.records]
    assert "AI model call" in msgs
    assert "AI model token usage" in msgs
    assert "SQL generation" in msgs
    assert "SQL execution" in msgs
    assert "SQL execution completed" in msgs

    token_records = [r for r in caplog.records if r.getMessage() == "AI model token usage"]
    assert len(token_records) == 2
    for tr in token_records:
        t_fields = getattr(tr, "fields", {})
        assert "input_tokens" in t_fields
        assert "output_tokens" in t_fields
        assert "total_tokens" in t_fields


def test_conversation_persistence_lifecycle():
    import uuid

    started_turns = []
    appended_messages = []
    completed_turns = []

    class FakeConversationRepo(ConversationRepository):
        def __init__(self):
            super().__init__(pool=cast(Any, object()))

        async def start_turn(self, conversation_id, user_id, execution_id, prompt):
            started_turns.append((conversation_id, user_id, execution_id, prompt))
            return ActiveTurn(
                conversation_id=conversation_id,
                turn_id=uuid.uuid4(),
                execution_id=execution_id,
            )

        async def append_message(self, turn, role, message_type, content, token_count=None, metadata=None):
            appended_messages.append((turn, role, message_type, content, token_count, metadata))

        async def complete_turn(self, turn, status, metadata=None):
            completed_turns.append((turn, status, metadata))

    repo = FakeConversationRepo()
    db = FakeDB()
    llm = FakeLLM([SQLGen(can_answer=True, sql="SELECT count(*) AS n FROM bookings")])
    agent = Agent(Settings(), db, llm, FakeSchema(), TRACER, conversation_repo=repo)
    conv_id = str(uuid.uuid4())
    req_id = str(uuid.uuid4())

    async def go():
        return [
            e
            async for e in agent.run(
                IDENT, "how many bookings?", req_id, DEFAULT_CONSTRAINTS, conversation_id=conv_id
            )
        ]

    evs = _run_async(go())
    assert evs[-1]["type"] == "final"

    # 1. StartTurn called once with user_id=7 and prompt
    assert len(started_turns) == 1
    assert str(started_turns[0][0]) == conv_id
    assert started_turns[0][1] == 7
    assert str(started_turns[0][2]) == req_id
    assert started_turns[0][3] == "how many bookings?"

    # 2. Appended messages:
    #    - LLM_CALL (sql_generation)
    #    - TOOL_CALL (execute_sql)
    #    - TOOL_RESULT (execute_sql)
    #    - LLM_CALL (answer_generation)
    #    - ASSISTANT_RESPONSE (final answer)
    msg_types = [(m[1], m[2]) for m in appended_messages]
    assert msg_types == [
        (MessageRole.ASSISTANT, MessageType.LLM_CALL),
        (MessageRole.TOOL, MessageType.TOOL_CALL),
        (MessageRole.TOOL, MessageType.TOOL_RESULT),
        (MessageRole.ASSISTANT, MessageType.LLM_CALL),
        (MessageRole.ASSISTANT, MessageType.ASSISTANT_RESPONSE),
    ]
    assert appended_messages[-1][3] == "There were 3."

    # 3. CompleteTurn called once with status=completed and usage metadata
    assert len(completed_turns) == 1
    assert completed_turns[0][1] == TurnStatus.COMPLETED
    meta = completed_turns[0][2]
    assert meta["llm_calls"] == 2
    assert meta["tool_calls"] == 1
    assert meta["error"] == ""


def test_conversation_repository_sql_flow():
    import uuid

    queries = []

    class FakeRepoConn:
        def transaction(self):
            class _Txn:
                async def __aenter__(self):
                    return self

                async def __aexit__(self, *exc):
                    return False

            return _Txn()

        async def execute(self, sql, *args):
            queries.append(("execute", " ".join(sql.split()), args))

        async def fetchval(self, sql, *args):
            norm = " ".join(sql.split())
            queries.append(("fetchval", norm, args))
            if "SELECT user_id FROM public.conversations" in norm:
                return 7
            if "MAX(turn_number)" in norm:
                return 1
            if "MAX(sequence)" in norm:
                return 1
            return 1

    class FakeRepoPool:
        def acquire(self):
            class _Acq:
                async def __aenter__(self):
                    return FakeRepoConn()

                async def __aexit__(self, *exc):
                    return False

            return _Acq()

    repo = ConversationRepository(cast(Any, FakeRepoPool()))
    cid = uuid.uuid4()
    eid = uuid.uuid4()

    async def go():
        turn = await repo.start_turn(cid, 7, eid, "  Hello   world  " + ("x" * 120))
        await repo.append_message(
            turn,
            MessageRole.ASSISTANT,
            MessageType.ASSISTANT_RESPONSE,
            "Answer text",
            token_count=42,
            metadata={"sql": "SELECT 1"},
        )
        await repo.complete_turn(turn, TurnStatus.COMPLETED, {"llm_calls": 2})
        return turn

    turn = _run_async(go())
    assert turn.conversation_id == cid
    assert turn.execution_id == eid
    assert len(conversation_title("a " * 80)) == 100
    assert conversation_title("a " * 80).endswith("...")
    assert any("INSERT INTO public.conversations" in q[1] for q in queries)
    assert any("INSERT INTO public.turns" in q[1] for q in queries)
    assert any("INSERT INTO public.messages" in q[1] for q in queries)
    assert any("UPDATE public.turns SET status = $2" in q[1] for q in queries)



