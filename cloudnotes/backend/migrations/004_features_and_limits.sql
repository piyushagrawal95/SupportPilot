-- AI rate limiting, note version history, and registered user devices

create table if not exists ai_rate_limits (
    id bigserial primary key,
    user_id text not null,
    kind text not null default 'ai',
    created_at timestamptz not null default now()
);

create index if not exists idx_ai_rate_limits_user_created
    on ai_rate_limits (user_id, created_at desc);

create index if not exists idx_ai_rate_limits_created
    on ai_rate_limits (created_at);

create table if not exists note_versions (
    id bigserial primary key,
    note_id bigint not null references notes(id) on delete cascade,
    user_id uuid not null,
    title text not null,
    body text not null,
    created_at timestamptz not null default now()
);

create index if not exists idx_note_versions_note_id
    on note_versions (note_id, id desc);

create index if not exists idx_note_versions_user_id
    on note_versions (user_id);

create table if not exists user_devices (
    id bigserial primary key,
    user_id uuid not null,
    device_id text not null,
    device_name text not null,
    last_seen_at timestamptz not null default now(),
    created_at timestamptz not null default now(),
    unique (user_id, device_id)
);

create index if not exists idx_user_devices_user_last_seen
    on user_devices (user_id, last_seen_at desc);

alter table if exists ai_rate_limits enable row level security;
alter table if exists note_versions enable row level security;
alter table if exists user_devices enable row level security;

do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then
        revoke all on ai_rate_limits, note_versions, user_devices from anon;
    end if;
end
$$;

do $$
begin
    if exists (select 1 from pg_namespace where nspname = 'auth') then
        drop policy if exists note_versions_select_own on note_versions;
        create policy note_versions_select_own on note_versions
            for select to authenticated
            using (auth.uid() = user_id);

        drop policy if exists note_versions_insert_own on note_versions;
        create policy note_versions_insert_own on note_versions
            for insert to authenticated
            with check (auth.uid() = user_id);

        drop policy if exists user_devices_select_own on user_devices;
        create policy user_devices_select_own on user_devices
            for select to authenticated
            using (auth.uid() = user_id);

        drop policy if exists user_devices_delete_own on user_devices;
        create policy user_devices_delete_own on user_devices
            for delete to authenticated
            using (auth.uid() = user_id);
    end if;
end
$$;
