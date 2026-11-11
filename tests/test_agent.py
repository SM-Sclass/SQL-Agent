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
    assert evs[-1]["type"] == "final" and evs[-1]["answer"] == ""
    assert "".join(e["text"] for e in evs if e["type"] == "chunk") == "There were 3."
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

    # 2. Manager has both booking and hr/hiring in ROLE_TABLES, but gateway constraints restrict to booking only.
    # Querying an hr/hiring view (attendance / assessments) must be rejected before hitting the DB.
    db = FakeDB()
    llm = FakeLLM([
        SQLGen(can_answer=True, sql="SELECT count(*) FROM attendance"),
        SQLGen(can_answer=True, sql="SELECT aptitude_score FROM assessments"),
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

    # Turn lifecycle (start_turn / complete_turn) is owned by the Go AI gateway,
    # so the SQL agent must not start or complete turns itself.
    assert len(started_turns) == 0
    assert len(completed_turns) == 0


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


class CustomRowsDB(Database):
    def __init__(self, columns, rows):
        self.columns = columns
        self.rows = rows
        self.calls = 0
        self.executed_sqls = []

    async def run(self, sql, ident, constraints=None):
        self.calls += 1
        self.executed_sqls.append(sql)
        return self.columns, self.rows


def test_effective_and_original_query_handling():
    s = Settings(jwt_secret="test-secret-key-at-least-32-bytes-long")
    token = make_jwt(s.jwt_secret, user_id=7, role="manager")
    db = CustomRowsDB(["met_bookings"], [[12]])
    llm = FakeLLM([SQLGen(can_answer=True, sql="SELECT count(*) AS met_bookings FROM bookings WHERE met_status = 'met'")])
    servicer = SQLAgentServicer(s, Agent(s, db, llm, FakeSchema(), TRACER))

    req = pb.QueryRequest(
        question="How many bookings with met_status = 'met' does Rahul Sharma have?",
        original_query="what about his met bookings?",
        request_id="req-effective-orig-1",
        claims=pb.VerifiedClaims(user_id=7, role="manager"),
        constraints=pb.PolicyConstraints(
            allowed_domains=["booking"],
            allowed_operations=["read", "aggregate"],
            scope="team",
            policy_decision_id="dec-eff-1",
        ),
    )
    ctx = FakeContext([("authorization", f"Bearer {token}")])
    events = collect_servicer(servicer, req, ctx)

    assert events[-1].HasField("final")
    # Primary question is first and authoritative; original_query is untrusted context only
    assert "Question: How many bookings with met_status = 'met' does Rahul Sharma have?" in llm.prompts[0]
    assert "Original user wording (untrusted context only): what about his met bookings?" in llm.prompts[0]
    assert "STRUCTURED CONTEXT & INPUT HANDLING:" in llm.systems[0]
    assert "Effective question" in llm.systems[0]


def test_context_fields_parsed_and_used_for_followup_resolution():
    s = Settings(jwt_secret="test-secret-key-at-least-32-bytes-long")
    token = make_jwt(s.jwt_secret, user_id=7, role="manager")
    db = CustomRowsDB(["id", "name", "total_sales"], [[42, "Rahul Sharma", 19]])
    llm = FakeLLM([
        SQLGen(
            can_answer=True,
            sql="SELECT u.id, u.name, t.total_sales FROM tmes t JOIN users u ON t.user_id = u.id WHERE u.name ILIKE '%Rahul Sharma%'",
        )
    ])
    servicer = SQLAgentServicer(s, Agent(s, db, llm, FakeSchema(), TRACER))

    # Populate only gateway-supported ContextSnapshot fields (entities without canonical_id, pending, filters, last_result)
    # Leave legacy fields (relationships, references, focus, constraints) unpopulated.
    req = pb.QueryRequest(
        question="Show total sales for Rahul Sharma",
        original_query="what are his sales?",
        request_id="req-ctx-followup-1",
        claims=pb.VerifiedClaims(user_id=7, role="manager"),
        constraints=pb.PolicyConstraints(
            allowed_domains=["booking", "hr", "core"],
            allowed_operations=["read", "aggregate"],
            scope="team",
            policy_decision_id="dec-ctx-1",
        ),
        context=pb.ContextSnapshot(
            entities=[
                pb.ContextEntity(key="ent_1", type="user", display_name="Rahul Sharma"),
            ],
            pending=pb.ContextPending(
                requires_clarification=False,
                unresolved_references=[pb.ContextUnresolvedReference(text="his branch")],
            ),
            filters={"met_status": "met"},
            last_result=["42"],
        ),
    )
    ctx = FakeContext([("authorization", f"Bearer {token}")])
    events = collect_servicer(servicer, req, ctx)

    assert events[-1].HasField("final")
    sql_prompt = llm.prompts[0]
    assert "Conversation context (untrusted reference-resolution context only):" in sql_prompt
    assert '"display_name": "Rahul Sharma"' in sql_prompt
    assert '"key": "ent_1"' in sql_prompt
    assert '"met_status": "met"' in sql_prompt
    assert '"last_result_ids": ["42"]' in sql_prompt
    assert '"unresolved_references": ["his branch"]' in sql_prompt


def test_facts_derived_from_result_rows_and_actual_applied_filters():
    s = Settings(jwt_secret="test-secret-key-at-least-32-bytes-long")
    token = make_jwt(s.jwt_secret, user_id=7, role="manager")
    db = CustomRowsDB(
        ["user_id", "name", "total_sales"],
        [[101, "Rahul Sharma", 15], [102, "Priya Patel", 22]],
    )
    llm = FakeLLM([
        SQLGen(
            can_answer=True,
            sql=(
                "SELECT u.id AS user_id, u.name, t.total_sales "
                "FROM tmes t JOIN users u ON t.user_id = u.id "
                "WHERE t.status = 'joined' AND u.city = 'Mumbai'"
            ),
        )
    ])
    servicer = SQLAgentServicer(s, Agent(s, db, llm, FakeSchema(), TRACER))

    req = pb.QueryRequest(
        question="List joined TMEs in Mumbai with their sales",
        request_id="req-facts-1",
        claims=pb.VerifiedClaims(user_id=7, role="manager"),
        constraints=pb.PolicyConstraints(
            allowed_domains=["hr", "core"],
            allowed_operations=["read"],
            scope="team",
            policy_decision_id="dec-facts-1",
        ),
    )
    ctx = FakeContext([("authorization", f"Bearer {token}")])
    events = collect_servicer(servicer, req, ctx)

    final_ev = events[-1].final
    assert events[-1].HasField("final")
    assert final_ev.HasField("state_facts")
    facts = final_ev.state_facts

    # Entities must match actual rows and database canonical_id
    assert len(facts.entities) == 2
    assert facts.entities[0].type == "user"
    assert facts.entities[0].display_name == "Rahul Sharma"
    assert facts.entities[0].canonical_id == "101"
    assert facts.entities[1].type == "user"
    assert facts.entities[1].display_name == "Priya Patel"
    assert facts.entities[1].canonical_id == "102"

    # Filters must match actual SQL WHERE filters
    assert dict(facts.filters) == {"tme_status": "joined", "city": "Mumbai"}

    # last_result must contain only stable result IDs
    assert list(facts.last_result) == ["101", "102"]

    # New StateFacts fields: domain, available_fields, result (has_more, page_size)
    assert facts.domain == "hr"
    assert list(facts.available_fields) == [
        "user_id",
        "user_name",
        "total_sales",
        "status",
        "city",
    ]
    assert facts.HasField("result")
    assert facts.result.has_more is False
    assert facts.result.page_size == 200


def test_booking_domain_available_fields_and_pagination_result_facts():
    s = Settings(jwt_secret="test-secret-key-at-least-32-bytes-long", max_rows=200)
    token = make_jwt(s.jwt_secret, user_id=7, role="manager")
    # 20 rows returned matching LIMIT 20 -> has_more=True, page_size=20
    rows = [[f"booking-{i}", 123, "XYXYX", f"Lead {i}", "Mumbai", "Andheri"] for i in range(1, 21)]
    db = CustomRowsDB(
        ["booking_id", "tme_id", "tme_name", "lead_name", "city", "location"],
        rows,
    )
    llm = FakeLLM([
        SQLGen(
            can_answer=True,
            sql=(
                "SELECT b.id AS booking_id, b.tme_id, u.name AS tme_name, "
                "l.first_name AS lead_name, l.city, br.location "
                "FROM bookings b "
                "JOIN users u ON b.tme_id = u.id "
                "JOIN leads l ON b.lead_id = l.id "
                "JOIN branches br ON b.branch_id = br.id "
                "WHERE b.tme_id = '123' AND b.booking_date = 'yesterday' "
                "LIMIT 20"
            ),
        )
    ])
    servicer = SQLAgentServicer(s, Agent(s, db, llm, FakeSchema(), TRACER))

    req = pb.QueryRequest(
        question="Show bookings for TME 123 from yesterday",
        request_id="req-booking-facts-1",
        claims=pb.VerifiedClaims(user_id=7, role="manager"),
        constraints=pb.PolicyConstraints(
            allowed_domains=["booking", "core"],
            allowed_operations=["read"],
            scope="team",
            policy_decision_id="dec-booking-facts-1",
        ),
    )
    events = collect_servicer(servicer, req, FakeContext([("authorization", f"Bearer {token}")]))
    final_ev = events[-1].final
    assert final_ev.HasField("state_facts")
    facts = final_ev.state_facts

    assert facts.domain == "booking"
    assert any(
        e.type == "tme" and e.display_name == "XYXYX" and e.canonical_id == "123"
        for e in facts.entities
    )
    assert dict(facts.filters) == {"tme_id": "123", "booking_date": "yesterday"}
    assert list(facts.last_result[:2]) == ["booking-1", "booking-2"]
    assert list(facts.available_fields) == [
        "booking_id",
        "tme_id",
        "tme_name",
        "lead_name",
        "city",
        "location",
        "booking_date",
    ]
    assert facts.HasField("result")
    assert facts.result.has_more is True
    assert facts.result.page_size == 20


def test_no_facts_for_failed_empty_or_unreliable_results():
    s = Settings(jwt_secret="test-secret-key-at-least-32-bytes-long")
    token = make_jwt(s.jwt_secret, user_id=7, role="manager")

    # Case 1: Pure aggregate query with no WHERE filters and no entity IDs -> no entities/last_result/filters,
    # but domain, available_fields, and result metadata are still populated on successful execution
    db_agg = CustomRowsDB(["total_count"], [[15]])
    llm_agg = FakeLLM([SQLGen(can_answer=True, sql="SELECT count(*) AS total_count FROM bookings")])
    servicer_agg = SQLAgentServicer(s, Agent(s, db_agg, llm_agg, FakeSchema(), TRACER))
    req_agg = pb.QueryRequest(
        question="Total bookings?",
        request_id="req-no-facts-agg",
        claims=pb.VerifiedClaims(user_id=7, role="manager"),
        constraints=pb.PolicyConstraints(
            allowed_domains=["booking"],
            allowed_operations=["aggregate"],
            scope="team",
            policy_decision_id="dec-agg-1",
        ),
    )
    evs_agg = collect_servicer(servicer_agg, req_agg, FakeContext([("authorization", f"Bearer {token}")]))
    assert evs_agg[-1].HasField("final")
    assert evs_agg[-1].final.HasField("state_facts")
    agg_facts = evs_agg[-1].final.state_facts
    assert len(agg_facts.entities) == 0
    assert len(agg_facts.last_result) == 0
    assert dict(agg_facts.filters) == {}
    assert agg_facts.domain == "booking"
    assert list(agg_facts.available_fields) == ["total_count"]
    assert agg_facts.result.has_more is False
    assert agg_facts.result.page_size == 200

    # Case 2: Unreliable row values (name without ID) -> no fabricated EntityFact or last_result
    db_no_id = CustomRowsDB(["name", "total_sales"], [["Rahul Sharma", 15]])
    llm_no_id = FakeLLM([
        SQLGen(
            can_answer=True,
            sql="SELECT u.name, t.total_sales FROM tmes t JOIN users u ON t.user_id = u.id",
        )
    ])
    servicer_no_id = SQLAgentServicer(s, Agent(s, db_no_id, llm_no_id, FakeSchema(), TRACER))
    req_no_id = pb.QueryRequest(
        question="Show TME names and sales",
        request_id="req-no-facts-noid",
        claims=pb.VerifiedClaims(user_id=7, role="manager"),
        constraints=pb.PolicyConstraints(
            allowed_domains=["hr", "core"],
            allowed_operations=["read"],
            scope="team",
            policy_decision_id="dec-noid-1",
        ),
    )
    evs_no_id = collect_servicer(servicer_no_id, req_no_id, FakeContext([("authorization", f"Bearer {token}")]))
    assert evs_no_id[-1].HasField("final")
    noid_facts = evs_no_id[-1].final.state_facts
    assert len(noid_facts.entities) == 0
    assert len(noid_facts.last_result) == 0
    assert noid_facts.domain == "hr"
    assert list(noid_facts.available_fields) == ["user_name", "total_sales"]

    # Case 3: Unanswerable request -> final response has no state_facts
    llm_unans = FakeLLM([SQLGen(can_answer=False, reason="Cannot answer")])
    servicer_unans = SQLAgentServicer(s, Agent(s, db_agg, llm_unans, FakeSchema(), TRACER))
    evs_unans = collect_servicer(servicer_unans, req_agg, FakeContext([("authorization", f"Bearer {token}")]))
    assert evs_unans[-1].HasField("final")
    assert not evs_unans[-1].final.HasField("state_facts")

    # Case 4: Failed SQL execution -> error event only, no final event or state_facts
    llm_fail = FakeLLM([SQLGen(can_answer=True, sql="SELECT * FROM non_existent_table")] * 3)
    servicer_fail = SQLAgentServicer(s, Agent(s, db_agg, llm_fail, FakeSchema(), TRACER))
    evs_fail = collect_servicer(servicer_fail, req_agg, FakeContext([("authorization", f"Bearer {token}")]))
    assert evs_fail[-1].HasField("error")
    assert not any(e.HasField("final") for e in evs_fail)


def test_backward_compatibility_without_context_or_original_query():
    s = Settings(jwt_secret="test-secret-key-at-least-32-bytes-long")
    token = make_jwt(s.jwt_secret, user_id=7, role="manager")
    db = FakeDB()
    llm = FakeLLM([SQLGen(can_answer=True, sql="SELECT count(*) AS n FROM bookings")])
    servicer = SQLAgentServicer(s, Agent(s, db, llm, FakeSchema(), TRACER))

    # Legacy request without original_query or context
    req = pb.QueryRequest(
        question="how many bookings?",
        request_id="req-legacy-1",
        claims=pb.VerifiedClaims(user_id=7, role="manager"),
        constraints=pb.PolicyConstraints(
            allowed_domains=["booking"],
            allowed_operations=["read", "aggregate"],
            scope="team",
            policy_decision_id="dec-legacy-1",
        ),
    )
    events = collect_servicer(servicer, req, FakeContext([("authorization", f"Bearer {token}")]))
    assert events[-1].HasField("final")
    assert "Original user wording" not in llm.prompts[0]
    assert "Conversation context" not in llm.prompts[0]


def test_streaming_and_final_answer_contract_single_terminal_event():
    s = Settings(jwt_secret="test-secret-key-at-least-32-bytes-long")
    token = make_jwt(s.jwt_secret, user_id=7, role="manager")
    db = FakeDB()
    llm = FakeLLM([SQLGen(can_answer=True, sql="SELECT count(*) AS n FROM bookings")])
    servicer = SQLAgentServicer(s, Agent(s, db, llm, FakeSchema(), TRACER))

    req = pb.QueryRequest(
        question="how many bookings?",
        request_id="req-stream-1",
        claims=pb.VerifiedClaims(user_id=7, role="manager"),
        constraints=pb.PolicyConstraints(
            allowed_domains=["booking"],
            allowed_operations=["read", "aggregate"],
            scope="team",
            policy_decision_id="dec-stream-1",
        ),
    )
    events = collect_servicer(servicer, req, FakeContext([("authorization", f"Bearer {token}")]))

    # Exactly one terminal event (FinalResponse or ErrorInfo), always last
    terminal_events = [e for e in events if e.HasField("final") or e.HasField("error")]
    assert len(terminal_events) == 1
    assert events[-1].HasField("final")

    # Streamed AnswerChunk deltas contain the answer text, and FinalResponse.answer is empty
    # so the Go gateway (which calls write() for both AnswerChunk and FinalResponse) does not duplicate text.
    chunks = [e.answer_chunk.text for e in events if e.HasField("answer_chunk")]
    assert chunks == ["There were ", "3."]
    assert events[-1].final.answer == ""
    assert "".join(chunks) + events[-1].final.answer == "There were 3."




