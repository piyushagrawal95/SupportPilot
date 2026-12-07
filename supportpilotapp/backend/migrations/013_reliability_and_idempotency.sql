-- 012_reliability_and_idempotency.sql
-- 1. Chat request-level idempotency to prevent duplicate tickets/messages on retries or concurrent sends
create table if not exists chat_requests (
    user_id text not null,
    request_id text not null,
    ticket_id bigint references tickets(id) on delete set null,
    reply_message_id bigint,
    status text not null default 'in_progress' check (status in ('in_progress', 'done', 'failed')),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    primary key (user_id, request_id)
);

-- 2. Track Stripe webhook processing status and last error for observability & retries
alter table stripe_events add column if not exists status text not null default 'pending';
alter table stripe_events add column if not exists last_error text;
