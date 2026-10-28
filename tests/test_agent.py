import asyncio
from types import SimpleNamespace

from app.agent import Agent
from app.auth import Identity
from app.config import Settings
from app.db import DBQueryError
from app.llm import Budget, SQLGen


class FakeLLM:
    def __init__(self, sqls):
        self.sqls = list(sqls)

    async def generate_sql(self, system, prompt, budget: Budget):
        budget.check(); budget.add(None, "sql")
        return self.sqls.pop(0)

    async def stream_answer(self, system, prompt, budget: Budget):
        budget.check(); budget.add(None, "answer")
        yield "There were "; yield "3."


class FakeDB:
    def __init__(self, fail_first=False):
        self.fail_first, self.calls = fail_first, 0

    async def run(self, sql, ident):
        self.calls += 1
        if self.fail_first and self.calls == 1:
            raise DBQueryError('column "x" does not exist')
        return ["n"], [[3]]


class FakeSchema:
    async def describe(self, tables):
        return "TABLE bookings\n  id integer"


TRACER = SimpleNamespace(start_as_current_span=lambda n: __import__("contextlib").nullcontext())
IDENT = Identity("7", "manager")


def collect(llm, db):
    agent = Agent(Settings(), db, llm, FakeSchema(), TRACER)

    async def go():
        return [e async for e in agent.run(IDENT, "how many?", "r1")]
    return asyncio.run(go())


def test_happy_path_ends_with_final():
    evs = collect(FakeLLM([SQLGen(can_answer=True, sql="SELECT count(*) AS n FROM bookings")]), FakeDB())
    assert evs[-1]["type"] == "final" and evs[-1]["answer"] == "There were 3."
    assert evs[-1]["usage"]["llm_calls"] == 2


def test_repair_after_db_error():
    llm = FakeLLM([SQLGen(can_answer=True, sql="SELECT x FROM bookings"),
                   SQLGen(can_answer=True, sql="SELECT count(*) AS n FROM bookings")])
    evs = collect(llm, FakeDB(fail_first=True))
    assert evs[-1]["type"] == "final"
    assert [e["attempt"] for e in evs if e["type"] == "sql"] == [1, 2]


def test_unauthorized_table_never_reaches_db():
    db = FakeDB()
    llm = FakeLLM([SQLGen(can_answer=True, sql="SELECT * FROM hiring_candidates")] * 3)
    evs = collect(llm, db)   # manager role may not read hiring_candidates
    assert evs[-1]["type"] == "error" and db.calls == 0


def test_unanswerable_is_graceful():
    evs = collect(FakeLLM([SQLGen(can_answer=False, reason="no such data")]), FakeDB())
    assert evs[-1]["type"] == "final" and evs[-1]["sql"] == ""
