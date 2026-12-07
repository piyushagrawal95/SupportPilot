-- CloudNotes Chat Rate Limits Table Migration
create table if not exists chat_rate_limits (
    id bigserial primary key,
    user_id text not null,
    created_at timestamptz not null default now()
);
create index if not exists idx_chat_rate_limits_user_time
    on chat_rate_limits (user_id, created_at);
