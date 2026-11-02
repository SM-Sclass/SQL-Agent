-- ==============================================================================
-- Secure Read-Only Schema & Views for TME SQL Agent
-- Run once as a PostgreSQL superuser / DB admin in 'tme_crm'.
-- ==============================================================================

-- 1. Create dedicated restricted user & schema
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'ai_readonly') THEN
        CREATE ROLE ai_readonly LOGIN PASSWORD 'readonly_ai_agent' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;
END $$;

-- Recreate schema cleanly (drops old views so modified column names/orders do not conflict)
DROP SCHEMA IF EXISTS ai_views CASCADE;
CREATE SCHEMA ai_views;

-- Revoke all direct table access on public from ai_readonly (fail-closed security)
REVOKE ALL ON SCHEMA public FROM ai_readonly;
ALTER ROLE ai_readonly SET default_transaction_read_only = on;
ALTER ROLE ai_readonly SET statement_timeout = '10s';
ALTER ROLE ai_readonly CONNECTION LIMIT 20;

-- ==============================================================================
-- 2. Secure Views in `ai_views` with (security_barrier = true)
--    - Sensitive columns (password hashes, secrets, auth tokens) are OMITTED.
--    - Row-level access is enforced via session settings (app.role, app.user_id).
-- ==============================================================================

-- ── 1. BRANCHES (Company-wide reference table) ──────────────────────────────
CREATE OR REPLACE VIEW ai_views.branches WITH (security_barrier = true) AS
SELECT 
    b.id,
    b.name,
    b.location,
    b.is_active
FROM public.branches b
WHERE current_setting('app.role', true) IS NOT NULL;


-- ── 2. USERS (Staff & Candidates) ───────────────────────────────────────────
-- CRITICAL: password column is strictly excluded.
CREATE OR REPLACE VIEW ai_views.users WITH (security_barrier = true) AS
SELECT 
    u.id,
    u.name,
    u.phone,
    u.city,
    u.dob,
    u.email,
    u.role,
    u.branch_id,
    u.manager_id,
    u.tl_id,
    u.hr_id,
    u.is_active,
    u.is_deleted,
    u.created_at
FROM public.users u
WHERE current_setting('app.role', true) = 'admin'
    OR (current_setting('app.role', true) = 'hr'
        AND (u.id = NULLIF(current_setting('app.user_id', true), '')::int 
            OR u.hr_id = NULLIF(current_setting('app.user_id', true), '')::int))
    OR (current_setting('app.role', true) = 'manager'
        AND (u.id = NULLIF(current_setting('app.user_id', true), '')::int 
            OR u.manager_id = NULLIF(current_setting('app.user_id', true), '')::int))
    OR (current_setting('app.role', true) = 'tl' 
        AND (u.id = NULLIF(current_setting('app.user_id', true), '')::int 
            OR u.tl_id = NULLIF(current_setting('app.user_id', true), '')::int));


-- ── 3. TMES (Telemarketing Executive profiles & stats) ──────────────────────
-- Salary is masked/hidden unless accessed by admin or HR.
CREATE OR REPLACE VIEW ai_views.tmes WITH (security_barrier = true) AS
SELECT 
    t.id,
    t.user_id,
    CASE 
        WHEN current_setting('app.role', true) IN ('admin', 'hr', 'hr-module-manager') THEN t.salary 
        ELSE NULL 
    END AS salary,
    t.experience,
    t.total_bookings,
    t.total_met,
    t.total_sales,
    t.fraud_count,
    t.qualification,
    t.rating,
    t.joining_date,
    t.status,
    t.employment_type,
    t.can_give_assessment_again,
    t.rejection_reason,
    t.termination_reason,
    t.planned_joining_date,
    t.tl_assigned_at,
    t.terminated_at,
    t.applied_at,
    t.rejected_at,
    t.created_at,
    t.updated_at
FROM public.tme t
LEFT JOIN public.users u ON t.user_id = u.id
WHERE current_setting('app.role', true) = 'admin'
    OR (current_setting('app.role', true) = 'hr'
        AND (u.hr_id = NULLIF(current_setting('app.user_id', true), '')::int))
    OR (current_setting('app.role', true) = 'manager' 
        AND (u.manager_id = NULLIF(current_setting('app.user_id', true), '')::int))
    OR (current_setting('app.role', true) = 'tl' 
        AND (u.tl_id = NULLIF(current_setting('app.user_id', true), '')::int));


-- ── 4. ASSESSMENTS (Candidate test scores & bands) ──────────────────────────
CREATE OR REPLACE VIEW ai_views.assessments WITH (security_barrier = true) AS
SELECT 
    ass.id,
    ass.candidate_id,
    ass.aptitude_score,
    ass.aptitude_max_score,
    ass.aptitude_percentage,
    ass.aptitude_iq_band,
    ass.work_ethic_score,
    ass.work_ethic_max_score,
    ass.work_ethic_percentage,
    ass.work_ethic_band,
    ass.combined_percentage,
    ass.assessment_details,
    ass.created_at,
    ass.updated_at
FROM public.assessments ass
LEFT JOIN public.users u ON ass.candidate_id = u.id
WHERE current_setting('app.role', true) = 'admin'
    OR (current_setting('app.role', true) = 'hr'
        AND u.hr_id = NULLIF(current_setting('app.user_id', true), '')::int)
    OR (current_setting('app.role', true) = 'manager' 
        AND u.manager_id = NULLIF(current_setting('app.user_id', true), '')::int);


-- ── 5. ATTENDANCE (Daily punch logs) ────────────────────────────────────────
CREATE OR REPLACE VIEW ai_views.attendance WITH (security_barrier = true) AS
SELECT 
    a.id,
    a.tme_id,
    a.date,
    a.time,
    a.attendance_status,
    a.created_at,
    a.updated_at
FROM public.attendance a
LEFT JOIN public.users u ON a.tme_id = u.id
WHERE current_setting('app.role', true) = 'admin'
    OR (current_setting('app.role', true) = 'hr'
        AND (u.hr_id = NULLIF(current_setting('app.user_id', true), '')::int))
    OR (current_setting('app.role', true) = 'manager' 
        AND (u.manager_id = NULLIF(current_setting('app.user_id', true), '')::int))
   OR (current_setting('app.role', true) = 'tl' 
        AND (u.tl_id = NULLIF(current_setting('app.user_id', true), '')::int));


-- ── 6. LEADS (Customer leads) ───────────────────────────────────────────────
CREATE OR REPLACE VIEW ai_views.leads WITH (security_barrier = true) AS
SELECT 
    l.id,
    l.first_name,
    l.middle_name,
    l.last_name,
    l.phone,
    l.city,
    l.source,
    l.created_at,
    l.updated_at
FROM public.leads l
WHERE current_setting('app.role', true) = 'admin'
   OR EXISTS (
       SELECT 1 FROM public.bookings b
       WHERE b.lead_id = l.id
         AND (
             (current_setting('app.role', true) = 'manager' AND b.manager_id = NULLIF(current_setting('app.user_id', true), '')::int)
          OR (current_setting('app.role', true) = 'tl' AND b.tl_id = NULLIF(current_setting('app.user_id', true), '')::int)
         )
   );


-- ── 7. BOOKINGS (Appointments & Met/Sale statuses) ───────────────────────────
CREATE OR REPLACE VIEW ai_views.bookings WITH (security_barrier = true) AS
SELECT 
    b.id,
    b.lead_id,
    b.branch_id,
    b.tme_id,
    b.tl_id,
    b.manager_id,
    b.booking_date,
    b.booking_time,
    b.met_status,
    b.sale_status,
    b.is_fraud,
    b.is_duplicate,
    b.verification_status,
    b.notes,
    b.created_at,
    b.updated_at
FROM public.bookings b
WHERE current_setting('app.role', true) = 'admin'
   OR (current_setting('app.role', true) = 'manager' 
       AND b.manager_id = NULLIF(current_setting('app.user_id', true), '')::int)
   OR (current_setting('app.role', true) = 'tl' 
       AND b.tl_id = NULLIF(current_setting('app.user_id', true), '')::int);


-- ── 8. EDIT REQUESTS (Audit & Pending corrections) ──────────────────────────
CREATE OR REPLACE VIEW ai_views.edit_requests WITH (security_barrier = true) AS
SELECT 
    er.id,
    er.table_name,
    er.record_id,
    er.lead_id,
    er.old_data,
    er.new_data,
    er.status,
    er.requested_by,
    er.actioned_by,
    er.actioned_at,
    er.rejection_reason,
    er.created_at,
    er.updated_at
FROM public.edit_requests er
WHERE current_setting('app.role', true) = 'admin'
    OR (current_setting('app.role', true) IN ('manager', 'entry-manager')
        AND er.requested_by = NULLIF(current_setting('app.user_id', true), '')::int);


-- ── 9. ISSUED OFFER LETTERS (HR offers) ─────────────────────────────────────
-- CRITICAL: `token` uuid is excluded to prevent leaking candidate claim tokens.
CREATE OR REPLACE VIEW ai_views.issued_offer_letter WITH (security_barrier = true) AS
SELECT 
    iol.id,
    iol.candidate_id,
    iol.issued_by,
    iol.offer_letter_status,
    iol.metadata,
    iol.sent_at,
    iol.candidate_response_status,
    iol.candidate_responded_at,
    iol.rejection_reason,
    iol.created_at,
    iol.updated_at
FROM public.issued_offer_letter iol
WHERE current_setting('app.role', true) IN ('admin', 'hr', 'hr-module-manager');


-- ── 10. REVIEWS (Customer Feedback) ─────────────────────────────────────────
CREATE OR REPLACE VIEW ai_views.reviews WITH (security_barrier = true) AS
SELECT 
    r.id,
    r.name,
    r.email,
    r.phone,
    r.review,
    r.rating,
    r.status,
    r.disabled_at,
    r.disabled_by,
    r.created_at,
    r.updated_at
FROM public.reviews r
WHERE current_setting('app.role', true) = 'admin';


-- ── 11. REPORTING ENTITIES (Telegram/Bot mapping) ───────────────────────────
CREATE OR REPLACE VIEW ai_views.reporting_entities WITH (security_barrier = true) AS
SELECT 
    re.id,
    re.chat_id,
    re.chat_user_id,
    re.user_id,
    re.entity_type,
    re.first_name,
    re.last_name,
    re.username,
    re.is_active,
    re.created_at,
    re.updated_at
FROM public.reporting_entities re
WHERE current_setting('app.role', true) = 'admin'
   OR re.user_id = NULLIF(current_setting('app.user_id', true), '')::int;


-- ── 12. AUDIT LOGS (System Change Trail) ────────────────────────────────────
-- action = status_change metadata = rejectionReason, terminationReason
CREATE OR REPLACE VIEW ai_views.audit_logs WITH (security_barrier = true) AS
SELECT 
    al.id,
    al.actor_id,
    al.entity_type,
    al.entity_id,
    al.action,
    al.old_value,
    al.new_value,
    al.metadata,
    al.created_at,
    al.updated_at
FROM public.audit_logs al
WHERE current_setting('app.role', true) IN ('admin', 'hr', 'hr-module-manager');


-- ── 13. CRON JOBS (Admin background tasks) ──────────────────────────────────
CREATE OR REPLACE VIEW ai_views.cron_jobs WITH (security_barrier = true) AS
SELECT 
    cj.id,
    cj.name,
    cj.description,
    cj.cron_expression,
    cj.action,
    cj.time,
    cj.is_active,
    cj.created_by,
    cj.created_at,
    cj.updated_at
FROM public.cron_jobs cj
WHERE current_setting('app.role', true) = 'admin';


-- ── 14. FAILED ACTIONS (Admin Error / Retries log) ───────────────────────────
-- Sending Offer letter (action = issuing_offer_letter, opened) (resolved) (ignored)
CREATE OR REPLACE VIEW ai_views.failed_actions WITH (security_barrier = true) AS
SELECT 
    fa.id,
    fa.action_name,
    fa.status,
    fa.metadata,
    fa.output,
    fa.attempts,
    fa.error,
    fa.created_at,
    fa.updated_at
FROM public.failed_actions fa
WHERE current_setting('app.role', true) IN ('admin', 'hr', 'hr-module-manager');


-- ── 15. SYSTEM SETTINGS (Admin platform config) ──────────────────────────────
CREATE OR REPLACE VIEW ai_views.system_settings WITH (security_barrier = true) AS
SELECT 
    ss.key,
    ss.value,
    ss.created_at,
    ss.updated_at,
    ss.updated_by
FROM public.system_settings ss
WHERE current_setting('app.role', true) = 'admin';


-- ==============================================================================
-- 3. Grant Permissions to `ai_readonly`
-- ==============================================================================
GRANT USAGE ON SCHEMA ai_views TO ai_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA ai_views TO ai_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA ai_views GRANT SELECT ON TABLES TO ai_readonly;

-- ==============================================================================
-- 4. Conversation History Tables (Transcript Persistence)
-- ==============================================================================
CREATE TABLE IF NOT EXISTS public.conversations (
    id UUID PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES public.users(id),
    title TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_message_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    summary TEXT
);

CREATE TABLE IF NOT EXISTS public.turns (
    id UUID PRIMARY KEY,
    conversation_id UUID NOT NULL REFERENCES public.conversations(id) ON DELETE CASCADE,
    turn_number INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (conversation_id, turn_number)
);

CREATE TABLE IF NOT EXISTS public.messages (
    id UUID PRIMARY KEY,
    turn_id UUID NOT NULL REFERENCES public.turns(id) ON DELETE CASCADE,
    conversation_id UUID NOT NULL REFERENCES public.conversations(id) ON DELETE CASCADE,
    execution_id UUID NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'tool', 'system')),
    type TEXT NOT NULL CHECK (type IN ('user_input', 'assistant_response', 'llm_call', 'tool_call', 'tool_result', 'system')),
    content TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    token_count INTEGER,
    sequence INTEGER NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (turn_id, sequence)
);

CREATE INDEX IF NOT EXISTS conversations_user_last_message_idx ON public.conversations (user_id, last_message_at DESC);
CREATE INDEX IF NOT EXISTS turns_conversation_turn_number_idx ON public.turns (conversation_id, turn_number);
CREATE INDEX IF NOT EXISTS messages_conversation_created_at_idx ON public.messages (conversation_id, created_at);
CREATE INDEX IF NOT EXISTS messages_turn_sequence_idx ON public.messages (turn_id, sequence);

GRANT USAGE ON SCHEMA public TO ai_readonly;
GRANT SELECT, INSERT, UPDATE ON public.conversations, public.turns, public.messages TO ai_readonly;
GRANT REFERENCES ON public.users TO ai_readonly;

