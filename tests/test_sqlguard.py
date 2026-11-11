import pytest
from app.policy import ValidatedConstraints
from app.sqlguard import SQLRejected, validate

ALLOWED = frozenset({"bookings", "users"})


def ok(sql):
    return validate(sql, ALLOWED, "ai_views", 100)


def test_simple_select_is_row_capped():
    out = ok("SELECT count(*) FROM bookings WHERE status = 'met'")
    assert out.endswith("LIMIT 100") and "ai_views.bookings" in out


def test_cte_and_join_allowed():
    out = ok("WITH m AS (SELECT user_id, count(*) c FROM bookings GROUP BY 1) "
             "SELECT u.name, m.c FROM m JOIN users u ON u.id = m.user_id")
    assert "ai_views.bookings" in out and "ai_views.users" in out


def test_union_allowed():
    out = ok("SELECT id FROM bookings UNION SELECT id FROM users")
    assert "ai_views.bookings" in out and "ai_views.users" in out


@pytest.mark.parametrize("sql", [
    "DELETE FROM bookings",
    "UPDATE bookings SET status='x'",
    "DROP TABLE bookings",
    "INSERT INTO bookings VALUES (1)",
    "SELECT 1; DROP TABLE bookings",
    "SELECT * INTO newt FROM bookings",
    "SELECT * FROM bookings FOR UPDATE",
    "SELECT pg_sleep(10)",
    "SELECT pg_read_file('/etc/passwd')",
    "SELECT set_config('app.role','admin',false)",
    "SELECT current_setting('app.role')",
    "SELECT * FROM generate_series(1,10)",
    "SELECT * FROM pg_catalog.pg_user",
    "SELECT * FROM public.bookings",
    "SELECT * FROM secrets",
    "VACUUM bookings",
    "",
])
def test_rejected(sql):
    with pytest.raises(SQLRejected):
        ok(sql)


def test_policy_denied_domain_in_validator():
    constraints = ValidatedConstraints(
        allowed_domains=frozenset({"booking"}),
        allowed_operations=frozenset({"read"}),
        scope="team",
        policy_decision_id="dec-1",
    )
    # Manager has attendance in ROLE_TABLES, but constraints only allow 'booking' domain (not 'hr')
    with pytest.raises(SQLRejected):
        validate(
            "SELECT attendance_status FROM attendance",
            frozenset({"bookings", "attendance"}),
            "ai_views",
            100,
            role="manager",
            constraints=constraints,
        )


def test_restricted_column_rejected_for_role():
    constraints = ValidatedConstraints(
        allowed_domains=frozenset({"hr"}),
        allowed_operations=frozenset({"read"}),
        scope="team",
        policy_decision_id="dec-2",
    )
    # Manager cannot select salary from tmes (only admin/hr/hr-module-manager can)
    with pytest.raises(SQLRejected):
        validate(
            "SELECT salary FROM tmes",
            frozenset({"tmes"}),
            "ai_views",
            100,
            role="manager",
            constraints=constraints,
        )
    # Admin can select salary from tmes
    admin_constraints = ValidatedConstraints(
        allowed_domains=frozenset({"hr"}),
        allowed_operations=frozenset({"read"}),
        scope="organization",
        policy_decision_id="dec-3",
    )
    out = validate(
        "SELECT salary FROM tmes",
        frozenset({"tmes"}),
        "ai_views",
        100,
        role="admin",
        constraints=admin_constraints,
    )
    assert "ai_views.tmes" in out

