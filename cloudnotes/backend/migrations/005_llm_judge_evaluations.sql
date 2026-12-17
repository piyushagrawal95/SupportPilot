-- Shared evaluation event schema for CloudNotes sampled monitoring (idempotent with SupportPilot 019)

create table if not exists llm_judge_evaluations (
    id bigserial primary key,
    evaluation_uid text not null unique,
    application text not null,
    feature text not null,
    model text not null,
    generator_model text,
    evaluation_mode text not null,
    test_run_id bigint,
    scenario_id text,
    expected_label text,
    overall_result text not null,
    criteria jsonb not null default '{}'::jsonb,
    failure_reason text,
    input_preview text,
    output_preview text,
    duration_ms integer,
    human_label text,
    human_notes text,
    calibrated_by text,
    calibrated_at timestamptz,
    created_at timestamptz not null default now()
);

create index if not exists idx_llm_judge_evals_created
    on llm_judge_evaluations (created_at desc);

alter table if exists llm_judge_evaluations enable row level security;

do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then
        revoke all on public.llm_judge_evaluations from anon;
    end if;
end
$$;
