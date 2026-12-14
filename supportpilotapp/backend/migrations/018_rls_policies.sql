-- Enable Row Level Security across all SupportPilot public tables so anon/authenticated Supabase client keys cannot read or mutate staff/customer/ticket/audit data.
do $$
declare
    tbl text;
    tables text[] := array[
        'tickets',
        'ticket_events',
        'stripe_events',
        'customers',
        'staff_users',
        'messages',
        'approvals',
        'actions',
        'settings',
        'email_outbox',
        'role_requests',
        'test_runs',
        'notes',
        'approval_tokens',
        'chat_requests',
        'staff_sessions',
        'login_attempts',
        'audit_logs',
        'security_alerts',
        'staff_invitations',
        'password_reset_attempts',
        'supportpilot_schema_migrations'
    ];
begin
    foreach tbl in array tables loop
        if to_regclass('public.' || tbl) is not null then
            execute format('alter table public.%I enable row level security', tbl);
            if exists (select 1 from pg_roles where rolname = 'anon') then
                execute format('revoke all on public.%I from anon', tbl);
            end if;
        end if;
    end loop;
end
$$;

-- Preserve owner-only authenticated policies on CloudNotes user-facing tables
do $$
begin
    if exists (select 1 from pg_namespace where nspname = 'auth') then
        if to_regclass('public.customers') is not null then
            drop policy if exists customers_select_own on public.customers;
            create policy customers_select_own on public.customers
                for select to authenticated
                using (auth.uid() = cloudnotes_user_id);
        end if;
    end if;
end
$$;
