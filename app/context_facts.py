"""Structured conversation context parsing and grounded StateFacts derivation.

Rules:
- ContextSnapshot from the gateway is untrusted reference-resolution metadata,
  never live business data or authorization state.
- StateFacts are derived strictly in application code from successfully executed,
  authorized query results and actual applied SQL filters.
- EntityFact.canonical_id must come from actual database result identifiers,
  never model-created or display-name-derived IDs.
- last_result must contain only stable result identifiers actually returned.
- domain, available_fields, and result (has_more, page_size) are derived from the
  executed SQL query, selected views, policy constraints, and returned row metadata.
- If a fact cannot be grounded reliably, omit it.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import sqlglot
from sqlglot import exp

from .policy import TABLE_DOMAINS, ValidatedConstraints
from .sqlguard import _unwrap_outer_limit

# Table -> singular entity type
TABLE_ENTITY_TYPE: dict[str, str] = {
    "branches": "branch",
    "users": "user",
    "tmes": "tme",
    "assessments": "assessment",
    "attendance": "attendance",
    "leads": "lead",
    "bookings": "booking",
    "edit_requests": "edit_request",
    "issued_offer_letter": "offer_letter",
    "reviews": "review",
    "reporting_entities": "reporting_entity",
    "audit_logs": "audit_log",
    "cron_jobs": "cron_job",
    "failed_actions": "failed_action",
    "system_settings": "system_setting",
}

# Explicit column alias -> entity_type for ID columns
EXPLICIT_ID_COLUMNS: dict[str, str] = {
    "user_id": "user",
    "tme_id": "tme",
    "lead_id": "lead",
    "branch_id": "branch",
    "booking_id": "booking",
    "candidate_id": "user",
    "tl_id": "user",
    "manager_id": "user",
    "hr_id": "user",
    "assessment_id": "assessment",
    "attendance_id": "attendance",
    "edit_request_id": "edit_request",
    "offer_letter_id": "offer_letter",
    "review_id": "review",
}

EXPLICIT_NAME_COLUMNS: dict[str, str] = {
    "user_name": "user",
    "tme_name": "tme",
    "lead_name": "lead",
    "branch_name": "branch",
    "candidate_name": "user",
    "tl_name": "user",
    "manager_name": "user",
    "hr_name": "user",
}

# Documented filter column normalization -> stable filter key
FILTER_KEY_MAP: dict[tuple[str | None, str], str] = {
    (None, "met_status"): "met_status",
    (None, "sale_status"): "sale_status",
    (None, "verification_status"): "verification_status",
    (None, "is_fraud"): "is_fraud",
    (None, "is_duplicate"): "is_duplicate",
    (None, "booking_date"): "booking_date",
    (None, "attendance_status"): "attendance_status",
    ("attendance", "status"): "attendance_status",
    ("tmes", "status"): "tme_status",
    ("edit_requests", "status"): "edit_request_status",
    ("issued_offer_letter", "status"): "offer_letter_status",
    (None, "offer_letter_status"): "offer_letter_status",
    (None, "candidate_response_status"): "candidate_response_status",
    ("reviews", "status"): "review_status",
    ("failed_actions", "status"): "failed_action_status",
    (None, "status"): "status",
    (None, "role"): "role",
    (None, "city"): "city",
    (None, "location"): "location",
    (None, "source"): "source",
    (None, "branch_id"): "branch_id",
    (None, "tme_id"): "tme_id",
    (None, "tl_id"): "tl_id",
    (None, "manager_id"): "manager_id",
    (None, "hr_id"): "hr_id",
    (None, "lead_id"): "lead_id",
    (None, "user_id"): "user_id",
    (None, "candidate_id"): "candidate_id",
    (None, "employment_type"): "employment_type",
    (None, "qualification"): "qualification",
    (None, "aptitude_iq_band"): "aptitude_iq_band",
    (None, "work_ethic_band"): "work_ethic_band",
    (None, "entity_type"): "entity_type",
    (None, "action"): "action",
    (None, "action_name"): "action_name",
    (None, "table_name"): "table_name",
    (None, "is_active"): "is_active",
    (None, "is_deleted"): "is_deleted",
    (None, "date"): "date",
    (None, "joining_date"): "joining_date",
}


@dataclass(frozen=True)
class ContextEntityItem:
    key: str
    type: str
    display_name: str


@dataclass(frozen=True)
class StructuredContext:
    entities: tuple[ContextEntityItem, ...] = ()
    pending_clarification: bool = False
    unresolved_references: tuple[str, ...] = ()
    filters: dict[str, str] = field(default_factory=dict)
    last_result: tuple[str, ...] = ()

    def is_empty(self) -> bool:
        return (
            not self.entities
            and not self.pending_clarification
            and not self.unresolved_references
            and not self.filters
            and not self.last_result
        )

    def to_prompt_block(self) -> str:
        """Render untrusted conversation context as structured JSON data for the prompt."""
        if self.is_empty():
            return ""
        payload: dict[str, Any] = {}
        if self.entities:
            payload["entities"] = [
                {"key": e.key, "type": e.type, "display_name": e.display_name}
                for e in self.entities
            ]
        if self.pending_clarification or self.unresolved_references:
            payload["pending"] = {
                "requires_clarification": self.pending_clarification,
                "unresolved_references": list(self.unresolved_references),
            }
        if self.filters:
            payload["filters"] = dict(sorted(self.filters.items()))
        if self.last_result:
            payload["last_result_ids"] = list(self.last_result)
        return json.dumps(payload, ensure_ascii=False)


@dataclass(frozen=True)
class DerivedEntityFact:
    type: str
    display_name: str
    canonical_id: str


@dataclass(frozen=True)
class DerivedResultFacts:
    has_more: bool
    page_size: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "has_more": self.has_more,
            "page_size": self.page_size,
        }


@dataclass(frozen=True)
class DerivedStateFacts:
    entities: tuple[DerivedEntityFact, ...] = ()
    filters: dict[str, str] = field(default_factory=dict)
    last_result: tuple[str, ...] = ()
    domain: str = ""
    available_fields: tuple[str, ...] = ()
    result: DerivedResultFacts | None = None

    def is_empty(self) -> bool:
        return (
            not self.entities
            and not self.filters
            and not self.last_result
            and not self.domain
            and not self.available_fields
            and self.result is None
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "entities": [
                {
                    "type": e.type,
                    "display_name": e.display_name,
                    "canonical_id": e.canonical_id,
                }
                for e in self.entities
            ],
            "filters": dict(self.filters),
            "last_result": list(self.last_result),
            "domain": self.domain,
            "available_fields": list(self.available_fields),
        }
        if self.result is not None:
            out["result"] = self.result.to_dict()
        return out


def _clean_str(val: Any, max_len: int = 200) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    return s[:max_len]


def parse_context_snapshot(raw_ctx: Any) -> StructuredContext | None:
    """Safely parse protobuf ContextSnapshot (or dict/None) into StructuredContext.
    Does not assume optional/legacy fields (relationships, references, focus, constraints) are populated."""
    if raw_ctx is None:
        return None

    # Dict support for internal/testing convenience
    if isinstance(raw_ctx, dict):
        entities_list: list[ContextEntityItem] = []
        for e in (raw_ctx.get("entities") or [])[:50]:
            if isinstance(e, dict):
                k = _clean_str(e.get("key"), 100)
                t = _clean_str(e.get("type"), 64).lower()
                d = _clean_str(e.get("display_name"), 200)
            else:
                k = _clean_str(getattr(e, "key", ""), 100)
                t = _clean_str(getattr(e, "type", ""), 64).lower()
                d = _clean_str(getattr(e, "display_name", ""), 200)
            if k or t or d:
                entities_list.append(ContextEntityItem(key=k, type=t, display_name=d))

        pending_raw = raw_ctx.get("pending")
        req_clar = False
        unresolved: list[str] = []
        if isinstance(pending_raw, dict):
            req_clar = bool(pending_raw.get("requires_clarification", False))
            for u in (pending_raw.get("unresolved_references") or [])[:20]:
                txt = _clean_str(u.get("text") if isinstance(u, dict) else u, 200)
                if txt:
                    unresolved.append(txt)

        filters_map: dict[str, str] = {}
        raw_filters = raw_ctx.get("filters") or {}
        if isinstance(raw_filters, dict):
            for k, v in list(raw_filters.items())[:50]:
                ks, vs = _clean_str(k, 64), _clean_str(v, 200)
                if ks and vs:
                    filters_map[ks] = vs

        last_res: list[str] = []
        for item in (raw_ctx.get("last_result") or [])[:50]:
            s = _clean_str(item, 100)
            if s:
                last_res.append(s)

        ctx = StructuredContext(
            entities=tuple(entities_list),
            pending_clarification=req_clar,
            unresolved_references=tuple(unresolved),
            filters=filters_map,
            last_result=tuple(last_res),
        )
        return None if ctx.is_empty() else ctx

    if isinstance(raw_ctx, StructuredContext):
        return None if raw_ctx.is_empty() else raw_ctx

    # Protobuf ContextSnapshot message
    entities_list = []
    for e in list(getattr(raw_ctx, "entities", None) or [])[:50]:
        k = _clean_str(getattr(e, "key", ""), 100)
        t = _clean_str(getattr(e, "type", ""), 64).lower()
        d = _clean_str(getattr(e, "display_name", ""), 200)
        if k or t or d:
            entities_list.append(ContextEntityItem(key=k, type=t, display_name=d))

    req_clar = False
    unresolved = []
    has_pending = (
        raw_ctx.HasField("pending")
        if hasattr(raw_ctx, "HasField")
        else getattr(raw_ctx, "pending", None) is not None
    )
    if has_pending:
        pending_msg = raw_ctx.pending
        req_clar = bool(getattr(pending_msg, "requires_clarification", False))
        for u in list(getattr(pending_msg, "unresolved_references", None) or [])[:20]:
            txt = _clean_str(getattr(u, "text", ""), 200)
            if txt:
                unresolved.append(txt)

    filters_map = {}
    raw_filters = getattr(raw_ctx, "filters", None)
    if raw_filters:
        for k, v in list(raw_filters.items())[:50]:
            ks, vs = _clean_str(k, 64), _clean_str(v, 200)
            if ks and vs:
                filters_map[ks] = vs

    last_res = []
    for item in list(getattr(raw_ctx, "last_result", None) or [])[:50]:
        s = _clean_str(item, 100)
        if s:
            last_res.append(s)

    ctx = StructuredContext(
        entities=tuple(entities_list),
        pending_clarification=req_clar,
        unresolved_references=tuple(unresolved),
        filters=filters_map,
        last_result=tuple(last_res),
    )
    return None if ctx.is_empty() else ctx


def _is_stable_id(val: Any) -> bool:
    """Return True if val is a non-empty, stable database identifier (integer, UUID, or compact key)."""
    if val is None or isinstance(val, (bool, float, dict, list)):
        return False
    if isinstance(val, int):
        return val > 0
    s = str(val).strip()
    if not s or len(s) > 64:
        return False
    if " " in s or "\n" in s or "\t" in s:
        return False
    # Numeric positive integer ID
    if s.isdigit():
        return int(s) > 0
    # Allow compact alphanumeric/UUID/slug keys (e.g. system_settings key, booking-1, or UUID)
    return all(c.isalnum() or c in "-_." for c in s)


def _is_valid_display_name(val: Any, canonical_id: str) -> bool:
    """Return True if val is a meaningful human-readable display name (not identical to a numeric ID)."""
    if val is None or isinstance(val, (bool, int, float, dict, list)):
        return False
    s = str(val).strip()
    if not s or len(s) > 200:
        return False
    if s == canonical_id and s.isdigit():
        return False
    return True


def _parse_select_ast(sql: str) -> tuple[exp.Select | None, dict[str, str]]:
    """Parse SQL and return the top-level Select node and alias->table mapping."""
    if not sql or not sql.strip():
        return None, {}
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except Exception:
        return None, {}
    if len(statements) != 1:
        return None, {}
    tree = statements[0]
    if isinstance(tree, exp.Select):
        tree = _unwrap_outer_limit(tree, 0)
    if not isinstance(tree, exp.Select):
        return None, {}

    alias_map: dict[str, str] = {}
    from_clause = tree.args.get("from_") or tree.args.get("from")
    if from_clause:
        for tbl in from_clause.find_all(exp.Table):
            t_name = tbl.name.lower()
            t_alias = (tbl.alias or t_name).lower()
            alias_map[t_alias] = t_name
            alias_map[t_name] = t_name
    for join in tree.args.get("joins") or []:
        if isinstance(join.this, exp.Table):
            t_name = join.this.name.lower()
            t_alias = (join.this.alias or t_name).lower()
            alias_map[t_alias] = t_name
            alias_map[t_name] = t_name
    return tree, alias_map


def _is_aggregate_select(select: exp.Select) -> bool:
    if select.args.get("group") is not None:
        return True
    for expr in select.expressions:
        if any(isinstance(n, exp.AggFunc) for n in expr.find_all(exp.AggFunc)):
            return True
    return False


def _extract_query_limit(select: exp.Select | None, max_rows: int) -> int:
    """Extract the effective page size / LIMIT from the SQL query (or fallback to max_rows)."""
    if select is not None:
        limit_node = select.args.get("limit")
        if isinstance(limit_node, exp.Limit) and limit_node.expression is not None:
            try:
                val = int(str(limit_node.expression.this).strip())
                if val > 0:
                    return min(val, max_rows) if max_rows > 0 else val
            except Exception:
                pass
    return max_rows if max_rows > 0 else 200


def _derive_domain(
    primary_table: str | None,
    selected_views: list[str],
    constraints: ValidatedConstraints | None,
) -> str:
    """Derive the primary domain for StateFacts from the queried views and policy constraints."""
    allowed_domains = constraints.allowed_domains if constraints else frozenset()

    # 1. If the primary table in FROM has a specific non-core domain (or core is the only domain), prefer it
    if primary_table and primary_table in TABLE_DOMAINS:
        dom = TABLE_DOMAINS[primary_table]
        if dom != "core" and (not allowed_domains or dom in allowed_domains):
            return dom

    # 2. Check other joined/selected views for a non-core primary domain permitted by constraints
    for v in selected_views:
        dom = TABLE_DOMAINS.get(v)
        if dom and dom != "core" and (not allowed_domains or dom in allowed_domains):
            return dom

    # 3. If constraints specify a single non-core domain, use it
    if allowed_domains:
        non_core = sorted(d for d in allowed_domains if d != "core")
        if len(non_core) == 1:
            return non_core[0]
        if len(allowed_domains) == 1:
            return next(iter(allowed_domains))

    # 4. Fallback to primary table domain or first selected view domain
    if primary_table and primary_table in TABLE_DOMAINS:
        return TABLE_DOMAINS[primary_table]
    for v in selected_views:
        if v in TABLE_DOMAINS:
            return TABLE_DOMAINS[v]
    return ""


@dataclass
class _ColumnLineage:
    output_name: str
    source_table: str | None
    source_column: str | None
    expr: exp.Expr | None


def _analyze_select_columns(
    select: exp.Select | None,
    alias_map: dict[str, str],
    columns: list[str],
    selected_views: list[str],
) -> list[_ColumnLineage]:
    """Map each returned result column to its underlying table and column in the SELECT list."""
    default_table = selected_views[0] if len(selected_views) == 1 else None
    unique_tables = set(alias_map.values())
    if default_table is None and len(unique_tables) == 1:
        default_table = next(iter(unique_tables))

    exprs = list(select.expressions) if select is not None else []
    lineages: list[_ColumnLineage] = []

    for idx, col_name in enumerate(columns):
        sel_expr = exprs[idx] if idx < len(exprs) else None
        src_table: str | None = None
        src_col: str | None = None

        if sel_expr is not None:
            inner = sel_expr.this if isinstance(sel_expr, exp.Alias) else sel_expr
            if isinstance(inner, exp.Column):
                src_col = inner.name.lower()
                if inner.table:
                    src_table = alias_map.get(inner.table.lower())
                else:
                    src_table = default_table
            else:
                # Could be CONCAT(first_name, ' ', last_name) for lead name
                col_refs = list(inner.find_all(exp.Column))
                if col_refs:
                    ref_tables = {
                        alias_map.get(c.table.lower(), default_table)
                        for c in col_refs
                    }
                    if len(ref_tables) == 1:
                        src_table = next(iter(ref_tables))
                    ref_cols = {c.name.lower() for c in col_refs}
                    if ref_cols <= {"first_name", "middle_name", "last_name"}:
                        src_col = "full_name"

        if src_table is None:
            src_table = default_table

        lineages.append(
            _ColumnLineage(
                output_name=col_name.lower(),
                source_table=src_table,
                source_column=src_col,
                expr=sel_expr,
            )
        )
    return lineages


def _derive_available_fields(
    columns: list[str],
    lineages: list[_ColumnLineage],
    select: exp.Select | None,
    alias_map: dict[str, str],
    default_table: str | None,
) -> list[str]:
    """Derive the list of normalized field names returned by the query and used in its WHERE/GROUP/ORDER clauses."""
    fields_out: list[str] = []
    seen: set[str] = set()

    def _add(name: str) -> None:
        n = name.strip().lower()
        if n and n not in seen:
            seen.add(n)
            fields_out.append(n)

    # 1. All returned SELECT columns (normalizing generic `id`/`name` to `<entity>_id`/`<entity>_name` when table is known,
    #    unless already aliased specifically by the query)
    for idx, col in enumerate(columns):
        lin = lineages[idx] if idx < len(lineages) else None
        raw_out = col.strip().lower()
        if lin and lin.source_table in TABLE_ENTITY_TYPE:
            ent = TABLE_ENTITY_TYPE[lin.source_table]
            if raw_out == "id" and lin.source_column == "id":
                _add(f"{ent}_id")
                continue
            if raw_out == "name" and lin.source_column == "name":
                _add(f"{ent}_name")
                continue
        _add(raw_out)

    # 2. Additional columns referenced in WHERE / GROUP BY / ORDER BY
    if select is not None:
        for clause_key in ("where", "group", "order"):
            clause = select.args.get(clause_key)
            if clause is None:
                continue
            for col_node in clause.find_all(exp.Column):
                c_name = col_node.name.lower()
                t_name = alias_map.get(col_node.table.lower()) if col_node.table else default_table
                if t_name in TABLE_ENTITY_TYPE:
                    ent = TABLE_ENTITY_TYPE[t_name]  # type: ignore[index]
                    if c_name == "id":
                        _add(f"{ent}_id")
                        continue
                    if c_name == "name":
                        _add(f"{ent}_name")
                        continue
                _add(c_name)

    return fields_out


def _extract_literal_value(node: exp.Expr) -> str | None:
    if isinstance(node, exp.Literal):
        val = str(node.this).strip()
        if val.startswith("%") and val.endswith("%") and len(val) > 2:
            val = val.strip("%").strip()
        return val if val else None
    if isinstance(node, exp.Boolean):
        return "true" if node.this else "false"
    if isinstance(node, (exp.Cast, exp.TryCast, exp.Paren)):
        return _extract_literal_value(node.this)
    return None


def _resolve_filter_key(col: exp.Column, alias_map: dict[str, str], default_table: str | None) -> str | None:
    col_name = col.name.lower()
    tbl_name = alias_map.get(col.table.lower()) if col.table else default_table
    if (tbl_name, col_name) in FILTER_KEY_MAP:
        return FILTER_KEY_MAP[(tbl_name, col_name)]
    if (None, col_name) in FILTER_KEY_MAP:
        return FILTER_KEY_MAP[(None, col_name)]
    return None


def extract_applied_filters(sql: str, selected_views: list[str] | None = None) -> dict[str, str]:
    """Extract grounded, deterministic key-value filters from the top-level WHERE clause of executed SQL."""
    select, alias_map = _parse_select_ast(sql)
    if select is None:
        return {}

    where_clause = select.args.get("where")
    if where_clause is None or where_clause.this is None:
        return {}

    views = selected_views or list(set(alias_map.values()))
    default_table = views[0] if len(views) == 1 else None

    conjuncts: list[exp.Expr] = []

    def _collect_and(node: exp.Expr) -> None:
        if isinstance(node, exp.Paren):
            _collect_and(node.this)
        elif isinstance(node, exp.And):
            _collect_and(node.left)
            _collect_and(node.right)
        else:
            conjuncts.append(node)

    _collect_and(where_clause.this)

    filters: dict[str, str] = {}
    conflicting_keys: set[str] = set()

    def _record(k: str, v: str) -> None:
        if not k or not v or len(v) > 120:
            return
        if k in conflicting_keys:
            return
        if k in filters and filters[k] != v:
            del filters[k]
            conflicting_keys.add(k)
            return
        filters[k] = v

    for cond in conjuncts:
        if isinstance(cond, (exp.EQ, exp.ILike, exp.Like)):
            left, right = cond.left, cond.right
            col_node = left if isinstance(left, exp.Column) else (right if isinstance(right, exp.Column) else None)
            val_node = right if col_node is left else left
            if col_node is not None and val_node is not None:
                key = _resolve_filter_key(col_node, alias_map, default_table)
                val = _extract_literal_value(val_node)
                if key and val is not None:
                    _record(key, val)
        elif isinstance(cond, exp.In):
            col_node = cond.this if isinstance(cond.this, exp.Column) else None
            if col_node is not None and cond.expressions:
                key = _resolve_filter_key(col_node, alias_map, default_table)
                vals: list[str] = []
                for item in cond.expressions:
                    v = _extract_literal_value(item)
                    if v is None:
                        vals = []
                        break
                    vals.append(v)
                if key and vals:
                    _record(key, ",".join(vals))
        elif isinstance(cond, exp.Is):
            col_node = cond.this if isinstance(cond.this, exp.Column) else None
            if col_node is not None and isinstance(cond.expression, exp.Boolean):
                key = _resolve_filter_key(col_node, alias_map, default_table)
                val = "true" if cond.expression.this else "false"
                if key:
                    _record(key, val)

    return filters


def derive_state_facts(
    sql: str,
    columns: list[str],
    rows: list[list[Any]],
    selected_views: list[str] | None = None,
    *,
    constraints: ValidatedConstraints | None = None,
    max_rows: int = 200,
) -> DerivedStateFacts | None:
    """Derive grounded StateFacts from successfully executed SQL and result rows.
    Returns None if no reliable facts can be grounded."""
    if not sql or not sql.strip():
        return None

    views = list(selected_views or [])
    select, alias_map = _parse_select_ast(sql)
    if not views and alias_map:
        views = sorted(set(alias_map.values()))

    primary_table: str | None = None
    if select is not None:
        from_clause = select.args.get("from_") or select.args.get("from")
        if from_clause:
            for tbl in from_clause.find_all(exp.Table):
                primary_table = tbl.name.lower()
                break
    if primary_table is None and len(views) == 1:
        primary_table = views[0]

    filters = extract_applied_filters(sql, views)
    domain = _derive_domain(primary_table, views, constraints)
    lineages = _analyze_select_columns(select, alias_map, columns, views)
    available_fields = _derive_available_fields(
        columns, lineages, select, alias_map, primary_table
    )
    page_size = _extract_query_limit(select, max_rows)
    row_count = len(rows) if rows else 0
    has_more = row_count >= page_size and page_size > 0
    result_facts = DerivedResultFacts(has_more=has_more, page_size=page_size)

    if not columns or not rows:
        if filters or domain or available_fields:
            return DerivedStateFacts(
                entities=(),
                filters=filters,
                last_result=(),
                domain=domain,
                available_fields=tuple(available_fields),
                result=result_facts,
            )
        return None

    # Identify candidate ID columns and display_name columns per entity type
    # Map entity_type -> {"id_idx": int, "name_indices": list[int], "is_primary": bool}
    entity_bindings: dict[str, dict[str, Any]] = {}
    primary_id_idx: int | None = None

    for idx, lin in enumerate(lineages):
        out_col = lin.output_name
        src_tbl = lin.source_table
        src_col = lin.source_column

        # Determine if this column is an entity ID
        ent_type_for_id: str | None = None
        is_primary_id = False

        if out_col in EXPLICIT_ID_COLUMNS:
            ent_type_for_id = EXPLICIT_ID_COLUMNS[out_col]
            if src_tbl == primary_table and src_col == "id":
                is_primary_id = True
        elif out_col == "id" or src_col == "id":
            if src_tbl and src_tbl in TABLE_ENTITY_TYPE:
                ent_type_for_id = TABLE_ENTITY_TYPE[src_tbl]
                if src_tbl == primary_table:
                    is_primary_id = True
        elif src_tbl == "system_settings" and (out_col == "key" or src_col == "key"):
            ent_type_for_id = "system_setting"
            if src_tbl == primary_table:
                is_primary_id = True

        if ent_type_for_id:
            b = entity_bindings.setdefault(
                ent_type_for_id, {"id_idx": None, "name_indices": [], "is_primary": False}
            )
            if b["id_idx"] is None or is_primary_id:
                b["id_idx"] = idx
            if is_primary_id:
                b["is_primary"] = True
                if primary_id_idx is None:
                    primary_id_idx = idx

        # Determine if this column is a display name
        ent_type_for_name: str | None = None
        if out_col in EXPLICIT_NAME_COLUMNS:
            ent_type_for_name = EXPLICIT_NAME_COLUMNS[out_col]
        elif out_col in ("name", "full_name", "username", "first_name", "last_name", "action_name"):
            if src_tbl and src_tbl in TABLE_ENTITY_TYPE:
                ent_type_for_name = TABLE_ENTITY_TYPE[src_tbl]
            elif len(views) == 1 and views[0] in TABLE_ENTITY_TYPE:
                ent_type_for_name = TABLE_ENTITY_TYPE[views[0]]
        elif src_col in ("name", "full_name", "username", "first_name", "last_name", "action_name"):
            if src_tbl and src_tbl in TABLE_ENTITY_TYPE:
                ent_type_for_name = TABLE_ENTITY_TYPE[src_tbl]

        if ent_type_for_name:
            b = entity_bindings.setdefault(
                ent_type_for_name, {"id_idx": None, "name_indices": [], "is_primary": False}
            )
            if idx not in b["name_indices"]:
                b["name_indices"].append(idx)

    # Special case: `tmes` joined with `users` where `u.name` is selected (entity_type="user")
    # and `t.id` (entity_type="tme") or `t.user_id` (entity_type="user") is selected.
    if "tme" in entity_bindings and "user" in entity_bindings:
        tme_b = entity_bindings["tme"]
        user_b = entity_bindings["user"]
        if not tme_b["name_indices"] and user_b["name_indices"]:
            tme_b["name_indices"] = list(user_b["name_indices"])

    # Determine primary ID column for last_result:
    # Only populate last_result when we have a grounded record/entity ID column (not pure aggregate counts without IDs)
    if primary_id_idx is None:
        id_candidates = [
            b["id_idx"] for b in entity_bindings.values() if b["id_idx"] is not None
        ]
        if len(id_candidates) == 1:
            primary_id_idx = id_candidates[0]

    entities_out: list[DerivedEntityFact] = []
    seen_entities: set[tuple[str, str]] = set()
    last_result_out: list[str] = []
    seen_last_result: set[str] = set()

    for row in rows:
        if not isinstance(row, (list, tuple)):
            continue

        # 1. Extract last_result IDs if primary_id_idx is grounded
        if primary_id_idx is not None and primary_id_idx < len(row):
            raw_id = row[primary_id_idx]
            if _is_stable_id(raw_id):
                cid = str(raw_id).strip()
                if cid not in seen_last_result:
                    seen_last_result.add(cid)
                    last_result_out.append(cid)

        # 2. Extract grounded EntityFacts (requires BOTH a real database canonical_id AND a display_name in the row)
        for ent_type, b in entity_bindings.items():
            id_idx = b["id_idx"]
            name_indices = b["name_indices"]
            if id_idx is None or not name_indices or id_idx >= len(row):
                continue
            raw_id = row[id_idx]
            if not _is_stable_id(raw_id):
                continue
            cid = str(raw_id).strip()

            name_parts: list[str] = []
            for n_idx in name_indices:
                if n_idx < len(row) and row[n_idx] is not None:
                    part = str(row[n_idx]).strip()
                    if part and part not in name_parts:
                        name_parts.append(part)
            disp = " ".join(name_parts).strip()
            if not _is_valid_display_name(disp, cid):
                continue

            dedup_key = (ent_type, cid)
            if dedup_key not in seen_entities:
                seen_entities.add(dedup_key)
                entities_out.append(
                    DerivedEntityFact(
                        type=ent_type,
                        display_name=disp[:200],
                        canonical_id=cid,
                    )
                )

    facts = DerivedStateFacts(
        entities=tuple(entities_out[:50]),
        filters=filters,
        last_result=tuple(last_result_out[:50]),
        domain=domain,
        available_fields=tuple(available_fields),
        result=result_facts,
    )
    return None if facts.is_empty() else facts
