"""Static validation of LLM-generated SQL. This is defence layer 1 (AST allowlist).
Layer 2 is the DB: read-only role + read-only txn + statement_timeout + scoped views."""
import sqlglot
from sqlglot import exp

from .policy import (
    TABLE_ALLOWED_DOMAINS,
    ValidatedConstraints,
    columns_map_for,
    is_role_allowed_constraints,
    tables_for,
)

FORBIDDEN_NODES = (
    exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter, exp.Merge,
    exp.Command, exp.Copy, exp.Into, exp.Lock, exp.Set, exp.Use, exp.Transaction,
    exp.Commit, exp.Rollback, exp.Grant,
)
FORBIDDEN_FUNC_PREFIXES = ("pg_", "lo_", "dblink", "set_config", "current_setting",
                           "txid_", "query_to_xml", "ts_debug", "version")


class SQLRejected(Exception):
    pass


def _is_aggregate_query(tree: exp.Expression) -> bool:
    """Return True if the query performs an aggregation (GROUP BY, aggregate functions, or DISTINCT count)."""
    if isinstance(tree, exp.Union):
        return _is_aggregate_query(tree.left) and _is_aggregate_query(tree.right)
    if not isinstance(tree, exp.Select):
        return False
    if tree.args.get("group") is not None:
        return True
    for expr in tree.expressions:
        if any(isinstance(n, exp.AggFunc) for n in expr.find_all(exp.AggFunc)):
            return True
    return False


def _validate_scope_and_columns(
    tree: exp.Expression,
    cte_names: set[str],
    allowed_tables: frozenset[str],
    allowed_columns: dict[str, frozenset[str]],
    schema: str,
) -> list[str]:
    """Validate all tables and columns across scopes, re-writing base tables to schema.table."""
    selected_views: set[str] = set()

    # First pass: validate every Table reference in the AST
    for t in tree.find_all(exp.Table):
        if not isinstance(t.this, exp.Identifier):
            raise SQLRejected("table-valued functions are not allowed")
        if t.catalog or (t.db and t.db.lower() != schema.lower()):
            raise SQLRejected(f"schema-qualified table not allowed: {t.sql()}")
        name = t.name.lower()
        if t.db == "" and name in cte_names:
            continue
        if name not in allowed_tables:
            raise SQLRejected(f"table not permitted: {name}")
        selected_views.add(name)
        if schema:
            t.set("db", exp.to_identifier(schema))

    if not selected_views:
        raise SQLRejected("query must reference at least one permitted view")

    # If allowed_columns is provided, enforce column-level permissions
    if allowed_columns:
        # Build CTE output columns map in order of declaration
        cte_cols: dict[str, set[str]] = {}
        for cte in tree.find_all(exp.CTE):
            c_name = cte.alias.lower()
            cols = set()
            if isinstance(cte.this, exp.Select):
                for sel_expr in cte.this.expressions:
                    if isinstance(sel_expr, exp.Star):
                        raise SQLRejected("SELECT * is not permitted inside CTEs when column validation is active")
                    alias = sel_expr.alias_or_name.lower()
                    if alias:
                        cols.add(alias)
            cte_cols[c_name] = cols

        # Validate each SELECT scope
        for select in tree.find_all(exp.Select):
            # Map alias -> table_or_cte_name in this SELECT
            scope_sources: dict[str, str] = {}
            from_clause = select.args.get("from_") or select.args.get("from")
            if from_clause:
                for tbl in from_clause.find_all(exp.Table):
                    t_name = tbl.name.lower()
                    t_alias = (tbl.alias or t_name).lower()
                    scope_sources[t_alias] = t_name
                    scope_sources[t_name] = t_name
            for join in select.args.get("joins") or []:
                if isinstance(join.this, exp.Table):
                    t_name = join.this.name.lower()
                    t_alias = (join.this.alias or t_name).lower()
                    scope_sources[t_alias] = t_name
                    scope_sources[t_name] = t_name

            # Collect output aliases of this SELECT (often referenced in GROUP BY / ORDER BY / HAVING)
            select_aliases: set[str] = set()
            for sel_expr in select.expressions:
                if isinstance(sel_expr, exp.Alias):
                    select_aliases.add(sel_expr.alias.lower())

            # Forbid bare SELECT * or table.* unless all columns of the target table are permitted
            # and explicitly known; fail closed on SELECT * if table has restricted columns or unknown source.
            for star in select.find_all(exp.Star):
                parent = star.parent
                if isinstance(parent, exp.Count):
                    continue
                raise SQLRejected("wildcard column selection (*) is not permitted; specify allowed columns explicitly")

            # Check direct column references belonging to this SELECT (not nested subqueries)
            for col in select.find_all(exp.Column):
                # Ensure this column belongs to the current `select` and not a nested subquery
                owner_select = col.find_ancestor(exp.Select)
                if owner_select is not select:
                    continue
                col_name = col.name.lower()
                tbl_qual = col.table.lower() if col.table else ""

                if tbl_qual:
                    target = scope_sources.get(tbl_qual)
                    if target is None:
                        # Could be correlated outer reference or unknown alias
                        for src_alias, src_name in scope_sources.items():
                            if src_alias == tbl_qual:
                                target = src_name
                                break
                    if target is None:
                        raise SQLRejected(f"unknown table or alias in column reference: {tbl_qual}.{col_name}")
                    if target in cte_cols:
                        if col_name not in cte_cols[target]:
                            raise SQLRejected(f"column not permitted from CTE {target}: {col_name}")
                    else:
                        perm_cols = allowed_columns.get(target, frozenset())
                        if col_name not in perm_cols:
                            raise SQLRejected(f"column not permitted: {target}.{col_name}")
                else:
                    # Unqualified column: may be a SELECT alias in GROUP BY / ORDER BY
                    if col_name in select_aliases:
                        continue
                    # Must exist and be permitted in all candidate sources, or uniquely in one source
                    matching_sources = []
                    for src_name in set(scope_sources.values()):
                        if src_name in cte_cols:
                            if col_name in cte_cols[src_name]:
                                matching_sources.append(src_name)
                        else:
                            if col_name in allowed_columns.get(src_name, frozenset()):
                                matching_sources.append(src_name)
                    if not matching_sources:
                        raise SQLRejected(f"column not permitted or unknown: {col_name}")

    return sorted(selected_views)


def validate(
    sql: str,
    allowed_tables: frozenset[str],
    schema: str,
    max_rows: int,
    *,
    role: str | None = None,
    constraints: ValidatedConstraints | None = None,
    allowed_columns: dict[str, frozenset[str]] | None = None,
) -> str:
    """Return a safe, row-capped SQL string using only permitted ai_views.* views or raise SQLRejected."""
    safe_sql, _ = validate_with_details(
        sql,
        allowed_tables,
        schema,
        max_rows,
        role=role,
        constraints=constraints,
        allowed_columns=allowed_columns,
    )
    return safe_sql


def _unwrap_outer_limit(tree: exp.Select, max_rows: int) -> exp.Expression:
    """If tree is already our outer `SELECT * FROM (<inner>) AS _q LIMIT <N>`, unwrap it."""
    if (
        len(tree.expressions) == 1
        and isinstance(tree.expressions[0], exp.Star)
        and tree.args.get("limit") is not None
    ):
        from_clause = tree.args.get("from_") or tree.args.get("from")
        if from_clause and isinstance(from_clause.this, exp.Subquery):
            sub = from_clause.this
            if sub.alias.lower() == "_q" and isinstance(sub.this, (exp.Select, exp.Union)):
                return sub.this
    return tree


def validate_with_details(
    sql: str,
    allowed_tables: frozenset[str],
    schema: str,
    max_rows: int,
    *,
    role: str | None = None,
    constraints: ValidatedConstraints | None = None,
    allowed_columns: dict[str, frozenset[str]] | None = None,
) -> tuple[str, list[str]]:
    """Validate SQL against AST rules, role tables/columns, and gateway policy constraints.
    Returns (safe_sql, selected_views)."""
    if not sql or not sql.strip():
        raise SQLRejected("empty query")
    if max_rows <= 0:
        raise SQLRejected("max_rows must be positive")
    if not schema or schema.lower() != "ai_views":
        raise SQLRejected(f"invalid schema {schema!r}: only 'ai_views' is permitted")

    effective_tables = set(allowed_tables)
    if role is not None:
        role_tables = tables_for(role, constraints)
        if not role_tables:
            raise SQLRejected(f"no permitted tables for role {role!r}")
        effective_tables &= set(role_tables)

    if constraints is not None:
        if not constraints.allowed_domains or not constraints.allowed_operations or not constraints.scope or not constraints.policy_decision_id:
            raise SQLRejected("incomplete policy constraints")
        if role is not None and not is_role_allowed_constraints(role, constraints):
            raise SQLRejected("policy constraints exceed role permissions")
        domain_permitted = {
            t for t in effective_tables
            if TABLE_ALLOWED_DOMAINS.get(t, frozenset()) & constraints.allowed_domains
        }
        effective_tables &= domain_permitted

    if not effective_tables:
        raise SQLRejected("no permitted views available for query")

    try:
        statements = sqlglot.parse(sql, read="postgres")
    except sqlglot.errors.ParseError as e:
        raise SQLRejected(f"could not parse SQL: {str(e)[:200]}") from e
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise SQLRejected("exactly one statement is allowed")
    tree = statements[0]
    if not isinstance(tree, (exp.Select, exp.Union)):
        raise SQLRejected("only SELECT queries are allowed")
    if isinstance(tree, exp.Select):
        tree = _unwrap_outer_limit(tree, max_rows)

    for node in tree.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise SQLRejected(f"forbidden construct: {type(node).__name__}")
        if isinstance(node, exp.Anonymous):
            name = node.name.lower()
            if name.startswith(FORBIDDEN_FUNC_PREFIXES):
                raise SQLRejected(f"forbidden function: {name}")
        if isinstance(node, exp.Func):
            func_sql = node.sql(dialect="postgres").lower()
            for pref in FORBIDDEN_FUNC_PREFIXES:
                if func_sql.startswith(pref):
                    raise SQLRejected(f"forbidden function: {pref}")

    # Enforce operation constraints (e.g., if only 'aggregate' is allowed, reject non-aggregate queries)
    if constraints is not None:
        if "read" not in constraints.allowed_operations:
            if "aggregate" in constraints.allowed_operations:
                if not _is_aggregate_query(tree):
                    raise SQLRejected("policy allows only aggregate operations")
            else:
                raise SQLRejected("no permitted read/aggregate operation in constraints")

    cte_names = {c.alias.lower() for c in tree.find_all(exp.CTE)}
    effective_cols = allowed_columns
    if effective_cols is None and role is not None:
        effective_cols = columns_map_for(role, frozenset(effective_tables))

    selected_views = _validate_scope_and_columns(
        tree,
        cte_names,
        frozenset(effective_tables),
        effective_cols or {},
        schema,
    )

    inner = tree.sql(dialect="postgres")
    return f"SELECT * FROM ({inner}) AS _q LIMIT {int(max_rows)}", selected_views

