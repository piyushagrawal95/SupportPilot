-- Ensure CloudNotes can deploy independently without depending on SupportPilot's 002_tables.sql
create table if not exists customers (
    id bigserial primary key,
    cloudnotes_user_id uuid not null unique,
    email text,
    stripe_customer_id text unique,
    created_at timestamptz not null default now()
);

create index if not exists idx_chat_rate_limits_user_created
    on chat_rate_limits (user_id, created_at desc);

create index if not exists idx_chat_rate_limits_created
    on chat_rate_limits (created_at);

-- Enable Row Level Security on all CloudNotes tables in public schema
alter table if exists notes enable row level security;
alter table if exists customers enable row level security;
alter table if exists chat_rate_limits enable row level security;
alter table if exists cloudnotes_schema_migrations enable row level security;

-- Revoke anon access safely when running on Supabase
do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then
        revoke all on notes, customers, chat_rate_limits, cloudnotes_schema_migrations from anon;
    end if;
end
$$;

-- Owner-only policies for authenticated Supabase JWT callers (backend Postgres/service roles bypass RLS)
do $$
begin
    if exists (select 1 from pg_namespace where nspname = 'auth') then
        drop policy if exists notes_select_own on notes;
        create policy notes_select_own on notes
            for select to authenticated
            using (auth.uid() = user_id);

        drop policy if exists notes_insert_own on notes;
        create policy notes_insert_own on notes
            for insert to authenticated
            with check (auth.uid() = user_id);

        drop policy if exists notes_update_own on notes;
        create policy notes_update_own on notes
            for update to authenticated
            using (auth.uid() = user_id)
            with check (auth.uid() = user_id);

        drop policy if exists notes_delete_own on notes;
        create policy notes_delete_own on notes
            for delete to authenticated
            using (auth.uid() = user_id);

        drop policy if exists customers_select_own on customers;
        create policy customers_select_own on customers
            for select to authenticated
            using (auth.uid() = cloudnotes_user_id);
    end if;
end
$$;
