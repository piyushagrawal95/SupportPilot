-- 011_approval_tokens_and_fixes.sql
-- 1. Per-approver unique tokens so we accurately record who approved/rejected and prevent link sharing across approvers
create table if not exists approval_tokens (
    id bigserial primary key,
    approval_id bigint not null references approvals(id) on delete cascade,
    approver_email text not null,
    token_hash text not null unique,
    created_at timestamptz not null default now(),
    used_at timestamptz
);

create index if not exists idx_approval_tokens_approval on approval_tokens(approval_id);

-- 2. Allow 'failed' and 'stale' statuses on approvals when execution fails or Stripe state changed before approval
alter table approvals drop constraint if exists approvals_status_check;
alter table approvals add constraint approvals_status_check
    check (status in ('pending', 'approved', 'rejected', 'expired', 'cancelled', 'failed', 'stale'));
