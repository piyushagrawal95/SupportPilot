-- 014_hardening_fixes.sql
-- Security, reliability, and configuration hardening:
-- 1. QA-014: Admin-issued single-use expiring staff invitations & active flag
alter table staff_users add column if not exists is_active boolean not null default true;

create table if not exists staff_invitations (
    id bigserial primary key,
    email text not null,
    role text not null check (role in ('agent', 'approver', 'admin', 'viewer')),
    token_hash text not null unique,
    invited_by bigint references staff_users(id) on delete set null,
    expires_at timestamptz not null,
    used_at timestamptz,
    used_by bigint references staff_users(id) on delete set null,
    revoked_at timestamptz,
    created_at timestamptz not null default now()
);
create index if not exists idx_staff_invitations_email on staff_invitations(lower(email), created_at desc);

-- 2. QA-016: Email outbox lease timestamp for stale 'sending' recovery
alter table email_outbox add column if not exists updated_at timestamptz not null default now();

-- 3. QA-009 & QA-015: Configurable LLM provider/model in settings (secrets remain env-only)
alter table settings add column if not exists llm_provider text not null default 'groq';
alter table settings add column if not exists llm_model text;
alter table settings add column if not exists llm_base_url text;

-- 4. QA-005: Clamp unsafe daily cap / single limit back to policy ceilings ($500 / $50)
update settings set daily_cap_cents = 50000, updated_at = now() where id = 1 and daily_cap_cents > 50000;
update settings set auto_refund_limit_cents = 5000, updated_at = now() where id = 1 and auto_refund_limit_cents > 5000;
