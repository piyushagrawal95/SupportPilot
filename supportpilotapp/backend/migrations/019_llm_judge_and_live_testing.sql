-- LLM-as-a-Judge evaluations, human calibration, production monitoring settings, and Live Testing Dashboard tables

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

create index if not exists idx_llm_judge_evals_app_mode
    on llm_judge_evaluations (application, evaluation_mode, created_at desc);

create index if not exists idx_llm_judge_evals_run
    on llm_judge_evaluations (test_run_id);

create table if not exists live_test_runs (
    id bigserial primary key,
    suite_scope text not null,
    status text not null default 'running',
    triggered_by text,
    total_tests integer not null default 0,
    passed_count integer not null default 0,
    failed_count integer not null default 0,
    blocked_count integer not null default 0,
    running_count integer not null default 0,
    not_run_count integer not null default 0,
    current_test_id text,
    current_step text,
    duration_ms integer,
    started_at timestamptz not null default now(),
    finished_at timestamptz
);

create index if not exists idx_live_test_runs_started
    on live_test_runs (started_at desc);

create table if not exists live_test_results (
    id bigserial primary key,
    run_id bigint not null references live_test_runs(id) on delete cascade,
    test_id text not null,
    name text not null,
    category text not null,
    application text not null,
    description text not null,
    status text not null default 'NOT_RUN',
    current_step text,
    input_summary text,
    expected_behavior text,
    actual_result text,
    api_endpoint text,
    response_snapshot jsonb,
    judge_result jsonb,
    error_message text,
    traceback text,
    logs jsonb not null default '[]'::jsonb,
    started_at timestamptz,
    finished_at timestamptz,
    duration_ms integer
);

create index if not exists idx_live_test_results_run_id
    on live_test_results (run_id, id asc);

alter table if exists settings
    add column if not exists judge_monitoring_enabled boolean not null default false;

alter table if exists settings
    add column if not exists judge_sample_rate_pct integer not null default 0;

alter table if exists llm_judge_evaluations enable row level security;
alter table if exists live_test_runs enable row level security;
alter table if exists live_test_results enable row level security;

do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then
        revoke all on public.llm_judge_evaluations, public.live_test_runs, public.live_test_results from anon;
    end if;
end
$$;
