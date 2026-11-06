"""Role -> queryable tables, domains, columns, operations, and scopes.
Fail-closed: unknown role, domain, operation, scope, or column gets nothing.

Table names are views in DB_SCHEMA (ai_views). Row-level scoping lives inside
those views, NOT here and NOT in the prompt.
Synchronized with sql/setup_readonly.sql and gateway pkg/policy.
"""
from dataclasses import dataclass

ALL_TABLES = frozenset({
    "branches", "users", "tmes", "assessments", "attendance",
    "leads", "bookings", "edit_requests", "issued_offer_letter",
    "reviews", "reporting_entities", "audit_logs", "cron_jobs",
    "failed_actions", "system_settings"
})

ROLE_TABLES: dict[str, frozenset[str]] = {
    "admin": ALL_TABLES,
    "manager": frozenset({
        "branches", "users", "tmes", "assessments", "attendance",
        "leads", "bookings", "edit_requests", "reporting_entities"
    }),
    "tl": frozenset({
        "branches", "users", "tmes", "attendance",
        "leads", "bookings"
    }),
    "hr": frozenset({
        "branches", "users", "tmes", "assessments", "attendance",
        "issued_offer_letter", "audit_logs", "failed_actions"
    }),
    "hr-module-manager": frozenset({
        "branches", "issued_offer_letter", "audit_logs", "failed_actions"
    }),
    "entry-manager": frozenset({
        "branches", "edit_requests", "leads"
    }),
}

VALID_DOMAINS = frozenset({"booking", "hiring", "hr", "core", "platform"})
VALID_OPERATIONS = frozenset({"read", "aggregate"})
VALID_SCOPES = frozenset({"self", "team", "branch", "organization"})

ROLE_DOMAINS: dict[str, frozenset[str]] = {
    "admin": frozenset({"booking", "hiring", "hr", "core", "platform"}),
    "manager": frozenset({"booking", "hiring", "hr", "core"}),
    "tl": frozenset({"booking", "hr", "core"}),
    "hr": frozenset({"hiring", "hr", "core"}),
    "hr-module-manager": frozenset({"hiring", "hr", "core"}),
    "entry-manager": frozenset({"booking", "core"}),
}

ROLE_OPERATIONS: dict[str, frozenset[str]] = {
    role: frozenset({"read", "aggregate"}) for role in ROLE_TABLES
}

ROLE_SCOPES: dict[str, frozenset[str]] = {
    "admin": frozenset({"self", "team", "branch", "organization"}),
    "manager": frozenset({"self", "team"}),
    "tl": frozenset({"self", "team"}),
    "hr": frozenset({"self", "team"}),
    "hr-module-manager": frozenset({"self", "organization"}),
    "entry-manager": frozenset({"self"}),
}

# Primary domain per view in ai_views
TABLE_DOMAINS: dict[str, str] = {
    "branches": "core",
    "users": "core",
    "reporting_entities": "core",
    "bookings": "booking",
    "leads": "booking",
    "edit_requests": "booking",
    "assessments": "hiring",
    "issued_offer_letter": "hiring",
    "tmes": "hr",
    "attendance": "hr",
    "audit_logs": "hr",
    "failed_actions": "hr",
    "reviews": "platform",
    "cron_jobs": "platform",
    "system_settings": "platform",
}

# Permitted domains for each view (reference tables in core can also support domain joins,
# and tmes/audit_logs/failed_actions span hr and hiring workflows).
TABLE_ALLOWED_DOMAINS: dict[str, frozenset[str]] = {
    "branches": frozenset({"core", "booking", "hr", "hiring", "platform"}),
    "users": frozenset({"core", "booking", "hr", "hiring", "platform"}),
    "reporting_entities": frozenset({"core", "booking", "hr", "platform"}),
    "bookings": frozenset({"booking"}),
    "leads": frozenset({"booking", "core"}),
    "edit_requests": frozenset({"booking", "core"}),
    "assessments": frozenset({"hiring"}),
    "issued_offer_letter": frozenset({"hiring"}),
    "tmes": frozenset({"core", "booking", "hr", "hiring"}),
    "attendance": frozenset({"hr"}),
    "audit_logs": frozenset({"hr", "hiring", "platform"}),
    "failed_actions": frozenset({"hr", "hiring", "platform"}),
    "reviews": frozenset({"platform"}),
    "cron_jobs": frozenset({"platform"}),
    "system_settings": frozenset({"platform"}),
}

# Exact columns exposed in sql/setup_readonly.sql for each ai_views.* view
VIEW_COLUMNS: dict[str, frozenset[str]] = {
    "branches": frozenset({"id", "name", "location", "is_active"}),
    "users": frozenset({
        "id", "name", "phone", "city", "dob", "email", "role",
        "branch_id", "manager_id", "tl_id", "hr_id", "is_active",
        "is_deleted", "created_at",
    }),
    "tmes": frozenset({
        "id", "user_id", "salary", "experience", "total_bookings",
        "total_met", "total_sales", "fraud_count", "qualification",
        "rating", "joining_date", "status", "employment_type",
        "can_give_assessment_again", "rejection_reason",
        "termination_reason", "planned_joining_date", "tl_assigned_at",
        "terminated_at", "applied_at", "rejected_at", "created_at",
        "updated_at",
    }),
    "assessments": frozenset({
        "id", "candidate_id", "aptitude_score", "aptitude_max_score",
        "aptitude_percentage", "aptitude_iq_band", "work_ethic_score",
        "work_ethic_max_score", "work_ethic_percentage", "work_ethic_band",
        "combined_percentage", "assessment_details", "created_at", "updated_at",
    }),
    "attendance": frozenset({
        "id", "tme_id", "date", "time", "attendance_status", "status",
        "created_at", "updated_at",
    }),
    "leads": frozenset({
        "id", "first_name", "middle_name", "last_name", "phone",
        "city", "source", "created_at", "updated_at",
    }),
    "bookings": frozenset({
        "id", "lead_id", "branch_id", "tme_id", "tl_id", "manager_id",
        "booking_date", "booking_time", "met_status", "sale_status",
        "is_fraud", "is_duplicate", "verification_status", "notes",
        "created_at", "updated_at",
    }),
    "edit_requests": frozenset({
        "id", "table_name", "record_id", "lead_id", "old_data", "new_data",
        "status", "requested_by", "actioned_by", "actioned_at",
        "rejection_reason", "created_at", "updated_at",
    }),
    "issued_offer_letter": frozenset({
        "id", "candidate_id", "issued_by", "offer_letter_status", "status",
        "metadata", "sent_at", "candidate_response_status",
        "candidate_responded_at", "rejection_reason", "created_at", "updated_at",
    }),
    "reviews": frozenset({
        "id", "name", "email", "phone", "review", "rating", "status",
        "disabled_at", "disabled_by", "created_at", "updated_at",
    }),
    "reporting_entities": frozenset({
        "id", "chat_id", "chat_user_id", "user_id", "entity_type",
        "first_name", "last_name", "username", "is_active",
        "created_at", "updated_at",
    }),
    "audit_logs": frozenset({
        "id", "actor_id", "entity_type", "entity_id", "action",
        "old_value", "new_value", "metadata", "created_at", "updated_at",
    }),
    "cron_jobs": frozenset({
        "id", "name", "description", "cron_expression", "action",
        "time", "is_active", "created_by", "created_at", "updated_at",
    }),
    "failed_actions": frozenset({
        "id", "action_name", "status", "metadata", "output",
        "attempts", "error", "created_at", "updated_at",
    }),
    "system_settings": frozenset({
        "key", "value", "created_at", "updated_at", "updated_by",
    }),
}

# Columns restricted to specific roles even when the table is otherwise accessible
RESTRICTED_COLUMNS: dict[tuple[str, str], frozenset[str]] = {
    ("tmes", "salary"): frozenset({"admin", "hr", "hr-module-manager"}),
}


@dataclass(frozen=True)
class ValidatedConstraints:
    allowed_domains: frozenset[str]
    allowed_operations: frozenset[str]
    scope: str
    policy_decision_id: str

    def to_log_dict(self) -> dict:
        return {
            "allowed_domains": sorted(self.allowed_domains),
            "allowed_operations": sorted(self.allowed_operations),
            "scope": self.scope,
            "policy_decision_id": self.policy_decision_id,
        }


def tables_for(role: str, constraints: ValidatedConstraints | None = None) -> frozenset[str]:
    role_tables = ROLE_TABLES.get(role.lower(), frozenset())
    if not role_tables or constraints is None:
        return role_tables
    if not is_role_allowed_constraints(role, constraints):
        return frozenset()
    return frozenset(
        t for t in role_tables
        if TABLE_ALLOWED_DOMAINS.get(t, frozenset()) & constraints.allowed_domains
    )


def columns_for(role: str, table: str) -> frozenset[str]:
    role_norm = role.lower()
    if table not in ROLE_TABLES.get(role_norm, frozenset()):
        return frozenset()
    base = VIEW_COLUMNS.get(table, frozenset())
    allowed = set()
    for col in base:
        permitted_roles = RESTRICTED_COLUMNS.get((table, col))
        if permitted_roles is not None and role_norm not in permitted_roles:
            continue
        allowed.add(col)
    return frozenset(allowed)


def columns_map_for(role: str, tables: frozenset[str] | None = None) -> dict[str, frozenset[str]]:
    target_tables = tables if tables is not None else tables_for(role)
    return {t: columns_for(role, t) for t in target_tables}


def is_role_allowed_constraints(role: str, constraints: ValidatedConstraints) -> bool:
    role_norm = role.lower()
    role_domains = ROLE_DOMAINS.get(role_norm, frozenset())
    role_ops = ROLE_OPERATIONS.get(role_norm, frozenset())
    role_scopes = ROLE_SCOPES.get(role_norm, frozenset())
    if not role_domains or not role_ops or not role_scopes:
        return False
    if not constraints.allowed_domains or not constraints.allowed_domains.issubset(role_domains):
        return False
    if not constraints.allowed_operations or not constraints.allowed_operations.issubset(role_ops):
        return False
    if constraints.scope not in role_scopes:
        return False
    if not constraints.policy_decision_id or not constraints.policy_decision_id.strip():
        return False
    return True

