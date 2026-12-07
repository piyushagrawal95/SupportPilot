-- 015_message_sender_metadata.sql
-- Track the exact staff sender name and ID per human message in ticket transcripts.
alter table messages add column if not exists sender_name text;
alter table messages add column if not exists sender_staff_id bigint references staff_users(id) on delete set null;
