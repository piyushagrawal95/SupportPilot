-- 016_password_reset_attempts.sql
-- Persist forgot-password rate limiting in PostgreSQL across restarts/instances.
create table if not exists password_reset_attempts (
    id bigserial primary key,
    email text not null,
    ip_address text not null,
    created_at timestamptz not null default now()
);
create index if not exists idx_password_reset_attempts_email_time
    on password_reset_attempts (email, created_at desc);
create index if not exists idx_password_reset_attempts_ip_time
    on password_reset_attempts (ip_address, created_at desc);
