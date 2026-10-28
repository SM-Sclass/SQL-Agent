"""Builds the schema context shown to the LLM, limited to the caller's permitted tables.
Add business meaning in DESCRIPTIONS / EXAMPLES: this is the single biggest accuracy lever."""
import time

from .db import Database
from .policy import columns_for

DESCRIPTIONS = {
    "branches": "Company branch locations. id is referenced by users.branch_id and bookings.branch_id.",
    "users": "Staff and candidate accounts. role is admin, hr, manager, tl, tme, hr-module-manager, entry-manager. manager_id, tl_id, hr_id link to supervisor users.id. Passwords are excluded.",
    "tmes": "Telemarketing Executive profiles & metrics. user_id references users.id. Tracks total_bookings, total_met, total_sales, fraud_count, rating, salary (masked unless admin/HR), status (applied, selected, joined, terminated).",
    "assessments": "Candidate test results. candidate_id references users.id. Contains aptitude_score, work_ethic_score, combined_percentage, aptitude_iq_band, and work_ethic_band.",
    "attendance": "Daily attendance punch records. tme_id references users.id. status is 'present' or 'absent'; if there no record exists of absent that means candidate is present only if there is absent record then he is absent. New record can be added for marking present but only if there is record of absent of the same day.",
    "leads": "Customer leads captured. id is referenced by bookings.lead_id and edit_requests.lead_id.",
    "bookings": "Customer appointments booked by staff. Links lead_id, branch_id, tme_id, tl_id, manager_id. met_status is 'met', 'not_met', 'pending', 're_booked'. sale_status is 'full', 'partial', 'token', 'no_sale', 'pending'. Flags is_fraud and is_duplicate. verification_status is 'pending', 'qualified', 'not_qualified', 'not_interested', 'not_reachable', 'switch_off', 'wrong_profile', 'interested', 'will_visit_venue'.",
    "edit_requests": "Pending and reviewed data edit requests. requested_by and actioned_by reference users.id. status is 'pending', 'approved', 'rejected'. Contains old_data and new_data diffs.",
    "issued_offer_letter": "Candidate offer letters issued by HR. candidate_id and issued_by reference users.id. status is 'pending', 'sent', 'failed'. candidate_response_status is 'pending', 'accepted', 'rejected'. Claim token omitted.",
    "reviews": "Customer feedback and ratings. status is 'pending', 'published', 'disabled'. rating is integer 1-5.",
    "reporting_entities": "Telegram/bot alerting chat IDs mapped to users. user_id references users.id. entity_type is 'admin' or 'manager'.",
    "audit_logs": "System event audit trail. actor_id references users.id. entity_type is target (e.g. 'tme', 'booking', 'lead'). Tracks action, old_value, new_value, metadata.",
    "cron_jobs": "Scheduled automated background jobs. created_by references users.id. Tracks cron_expression, action, time, is_active.",
    "failed_actions": "Failed background operations requiring audit or retry (e.g. issuing_offer_letter). status is 'opened', 'resolved', 'ignored'.",
    "system_settings": "Global platform configurations. Key-value store with JSONB value and updated_by referencing users.id.",
}

EXAMPLES = [
    ("How many bookings were met this month?",
     "SELECT count(*) AS met_bookings FROM bookings WHERE met_status = 'met' "
     "AND date_trunc('month', booking_date) = date_trunc('month', (now() AT TIME ZONE 'Asia/Kolkata')::date)"),
    ("Show top 5 TMEs by total sales",
     "SELECT u.name, t.total_sales, t.total_bookings, t.total_met "
     "FROM tmes t JOIN users u ON t.user_id = u.id "
     "ORDER BY t.total_sales DESC LIMIT 5"),
    ("How many staff are absent today?",
     "SELECT count(*) AS absent_count FROM attendance "
     "WHERE date = (now() AT TIME ZONE 'Asia/Kolkata')::date AND status = 'absent'"),
    ("How many staff were absent first then marked present today?",
     "SELECT COUNT(DISTINCT tme_id) AS tmes_marked_present_today FROM attendance "
     "WHERE status = 'present' AND date = (now() AT TIME ZONE 'Asia/Kolkata')::date "
    ),
]


class SchemaProvider:
    def __init__(self, db: Database, ttl_s: int = 300):
        self.db, self.ttl = db, ttl_s
        self._cache: dict[tuple, tuple[float, str]] = {}

    async def describe(self, tables: frozenset[str], role: str | None = None) -> str:
        cache_key = (tables, role.lower() if role else None)
        hit = self._cache.get(cache_key)
        if hit and time.monotonic() - hit[0] < self.ttl:
            return hit[1]
        cols = await self.db.introspect(tables)
        lines = []
        for t in sorted(cols):
            allowed_cols = columns_for(role, t) if role else None
            filtered_cols = [
                (c, typ) for c, typ in cols[t]
                if allowed_cols is None or c.lower() in allowed_cols
            ]
            if not filtered_cols:
                continue
            lines.append(f"TABLE {t} -- {DESCRIPTIONS.get(t, '')}")
            lines += [f"  {c} {typ}" for c, typ in filtered_cols]
        text = "\n".join(lines)
        self._cache[cache_key] = (time.monotonic(), text)
        return text
