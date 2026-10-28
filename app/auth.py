from dataclasses import dataclass

import jwt

from .config import Settings
from .policy import (
    VALID_DOMAINS,
    VALID_OPERATIONS,
    VALID_SCOPES,
    ValidatedConstraints,
    is_role_allowed_constraints,
    tables_for,
)


class AuthError(Exception):
    pass


class PolicyError(Exception):
    pass


@dataclass(frozen=True)
class Identity:
    user_id: str
    role: str


def authenticate(metadata, s: Settings) -> Identity:
    """Verify the JWT forwarded by the router/Go service. Never trust identity from the request body."""
    md = {k.lower(): v for k, v in metadata}
    header = md.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise AuthError("missing bearer token")
    try:
        claims = jwt.decode(
            header[7:], s.jwt_secret, algorithms=[s.jwt_algorithm],
            options={"require": ["exp"]},
        )
    except jwt.PyJWTError as e:
        raise AuthError(f"invalid token: {e}") from e
    if "userId" not in claims or claims["userId"] is None or str(claims["userId"]).strip() == "":
        raise AuthError("missing userId in token")
    role = str(claims.get("role", "")).strip().lower()
    if not tables_for(role):
        raise AuthError("role has no data access")
    return Identity(user_id=str(claims["userId"]).strip(), role=role)


def verify_gateway_contract(ident: Identity, request) -> ValidatedConstraints:
    """Enforce the gateway authorization contract end-to-end (fail-closed)."""
    if request is None:
        raise PolicyError("missing request")

    has_claims = request.HasField("claims") if hasattr(request, "HasField") else getattr(request, "claims", None) is not None
    if not has_claims:
        raise PolicyError("missing verified claims")

    req_claims = request.claims
    req_role = (req_claims.role or "").strip().lower()
    if req_claims.user_id <= 0 or not req_role:
        raise PolicyError("incomplete verified claims")
    if str(req_claims.user_id) != ident.user_id or req_role != ident.role:
        raise PolicyError("request claims do not match verified JWT identity/role")

    has_constraints = request.HasField("constraints") if hasattr(request, "HasField") else getattr(request, "constraints", None) is not None
    if not has_constraints:
        raise PolicyError("missing policy constraints")

    c = request.constraints
    raw_domains = [d.strip().lower() for d in (c.allowed_domains or []) if d and d.strip()]
    raw_ops = [op.strip().lower() for op in (c.allowed_operations or []) if op and op.strip()]
    scope = (c.scope or "").strip().lower()
    decision_id = (c.policy_decision_id or "").strip()

    if not raw_domains or len(raw_domains) != len(c.allowed_domains):
        raise PolicyError("missing or empty allowed_domains")
    if not raw_ops or len(raw_ops) != len(c.allowed_operations):
        raise PolicyError("missing or empty allowed_operations")
    if not scope or scope == "unspecified":
        raise PolicyError("missing or unspecified scope")
    if not decision_id:
        raise PolicyError("missing policy_decision_id")

    domains = frozenset(raw_domains)
    operations = frozenset(raw_ops)

    if not domains.issubset(VALID_DOMAINS):
        raise PolicyError("invalid allowed_domains")
    if not operations.issubset(VALID_OPERATIONS):
        raise PolicyError("invalid allowed_operations")
    if scope not in VALID_SCOPES:
        raise PolicyError("invalid scope")

    validated = ValidatedConstraints(
        allowed_domains=domains,
        allowed_operations=operations,
        scope=scope,
        policy_decision_id=decision_id,
    )
    if not is_role_allowed_constraints(ident.role, validated):
        raise PolicyError("policy constraints exceed role permissions")
    if not tables_for(ident.role, validated):
        raise PolicyError("no permitted views for role and constraints")
    return validated

