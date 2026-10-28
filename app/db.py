import asyncpg

from .auth import Identity
from .config import Settings
from .policy import ValidatedConstraints, tables_for
from .sqlguard import SQLRejected, validate


class QueryTimeout(Exception):
    pass


class DBQueryError(Exception):
    """Bad generated SQL (syntax, unknown column...). Safe to feed back to the LLM for repair."""


class Database:
    def __init__(self, s: Settings):
        self.s = s
        self.pool: asyncpg.Pool | None = None

    async def start(self):
        self.pool = await asyncpg.create_pool(self.s.db_dsn, min_size=1, max_size=self.s.db_pool_max)

    async def close(self):
        if self.pool:
            await self.pool.close()
            self.pool = None

    async def run(self, sql: str, ident: Identity, constraints: ValidatedConstraints | None = None):
        """Execute validated SQL in a read-only txn. Identity comes from the verified JWT and is
        exposed to the scoped views via transaction-local settings (never via the LLM)."""
        allowed = tables_for(ident.role, constraints)
        safe_sql = validate(
            sql,
            allowed,
            self.s.db_schema,
            self.s.max_rows,
            role=ident.role,
            constraints=constraints,
        )
        if self.pool is None:
            raise RuntimeError("Database pool not initialized. Call 'await db.start()' first.")
        async with self.pool.acquire() as conn:
            try:
                async with conn.transaction(readonly=True):
                    await conn.execute(
                        "SELECT set_config('statement_timeout', $1, true),"
                        " set_config('app.user_id', $2, true),"
                        " set_config('app.role', $3, true),"
                        " set_config('search_path', $4, true)",
                        str(self.s.db_statement_timeout_ms), ident.user_id, ident.role, self.s.db_schema,
                    )
                    rows = await conn.fetch(safe_sql)
            except asyncpg.QueryCanceledError as e:
                raise QueryTimeout("query exceeded time limit") from e
            except asyncpg.PostgresError as e:
                raise DBQueryError(str(e)[:300]) from e
        columns = list(rows[0].keys()) if rows else []
        return columns, [list(r.values()) for r in rows]

    async def introspect(self, tables: frozenset[str]) -> dict[str, list[tuple[str, str]]]:
        if self.pool is None:
            raise RuntimeError("Database pool not initialized. Call 'await db.start()' first.")
        async with self.pool.acquire() as conn:
            recs = await conn.fetch(
                "SELECT table_name, column_name, data_type FROM information_schema.columns"
                " WHERE table_schema = $1 AND table_name = ANY($2::text[])"
                " ORDER BY table_name, ordinal_position",
                self.s.db_schema, list(tables),
            )
        out: dict[str, list[tuple[str, str]]] = {}
        for r in recs:
            out.setdefault(r["table_name"], []).append((r["column_name"], r["data_type"]))
        return out
