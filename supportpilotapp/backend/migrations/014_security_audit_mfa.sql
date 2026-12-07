-- 013: Auth session versioning, Staff TOTP MFA, persistent login throttling,
-- immutable audit logs, and suspicious activity security alerts.

alter table staff_users add column if not exists session_version int not null default 1;
alter table staff_users add column if not exists mfa_enabled boolean not null default false;
alter table staff_users add column if not exists mfa_secret text;
alter table staff_users add column if not exists mfa_recovery_hashes jsonb not null default '[]'::jsonb;

create table if not exists staff_sessions (
    id bigserial primary key,
    staff_user_id bigint not null references staff_users(id) on delete cascade,
    refresh_token_hash text not null unique,
    user_agent text,
    ip_address text,
    expires_at timestamptz not null,
    revoked_at timestamptz,
    created_at timestamptz not null default now()
);
create index if not exists idx_staff_sessions_user on staff_sessions(staff_user_id, revoked_at);

create table if not exists login_attempts (
    id bigserial primary key,
    rate_key text not null,
    email text,
    ip_address text,
    success boolean not null default false,
    created_at timestamptz not null default now()
);
create index if not exists idx_login_attempts_key_time on login_attempts(rate_key, created_at desc);

create table if not exists audit_logs (
    id bigserial primary key,
    actor_type text not null,
    actor_id text,
    actor_role text,
    actor_email text,
    action text not null,
    target_type text,
    target_id text,
    ticket_id bigint,
    status text not null default 'ok',
    ip_address text,
    request_id text,
    details jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now()
);
create index if not exists idx_audit_logs_created on audit_logs(created_at desc);
create index if not exists idx_audit_logs_action on audit_logs(action, created_at desc);

-- Protect audit_logs from application-level modification or deletion
create or replace function prevent_audit_log_mutation()
returns trigger language plpgsql as $$
begin
    raise exception 'audit_logs records are immutable and cannot be modified or deleted';
end;
$$;

drop trigger if exists trg_audit_logs_immutable_upd on audit_logs;
create trigger trg_audit_logs_immutable_upd
before update or delete on audit_logs
for each row execute function prevent_audit_log_mutation();

create table if not exists security_alerts (
    id bigserial primary key,
    kind text not null,
    severity text not null default 'medium',
    actor_ref text,
    ticket_id bigint,
    summary text not null,
    details jsonb not null default '{}'::jsonb,
    status text not null default 'open',
    reviewed_by bigint references staff_users(id),
    reviewed_at timestamptz,
    resolution_note text,
    created_at timestamptz not null default now()
);
create index if not exists idx_security_alerts_status_time on security_alerts(status, created_at desc);
