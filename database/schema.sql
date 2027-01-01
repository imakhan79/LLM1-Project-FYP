-- MeetMind AI database schema (Supabase PostgreSQL).
-- Run once on an empty project. It runs as one transaction.
-- Ownership: every row carries user_id. Composite foreign keys guarantee that a
-- child row belongs to the same user and meeting as its parent.

begin;

create schema if not exists private;
revoke all on schema private from public, anon, authenticated;

create function private.set_updated_at() returns trigger
language plpgsql set search_path = '' as $$
begin
  new.updated_at := now();
  return new;
end $$;

-- 1. profiles
create table public.profiles (
  id uuid primary key references auth.users (id) on delete cascade,
  full_name text not null default '' check (char_length(full_name) <= 120),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- 2. meetings
create table public.meetings (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  title text not null check (char_length(btrim(title)) between 1 and 200),
  meeting_date timestamptz not null default now(),
  duration_seconds numeric(10, 2) not null default 0 check (duration_seconds >= 0),
  status text not null default 'draft' check (status in
    ('draft', 'processing', 'transcribed', 'summarized', 'approved', 'failed')),
  notes text not null default '',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (id, user_id)
);

-- 3. participants
create table public.participants (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid(),
  meeting_id uuid not null,
  name text not null check (char_length(btrim(name)) between 1 and 120),
  email text check (email like '%_@_%'),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  foreign key (meeting_id, user_id) references public.meetings (id, user_id) on delete cascade
);

-- 4. audio_files (metadata only; storage_path is set only if upload is enabled)
create table public.audio_files (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid(),
  meeting_id uuid not null,
  kind text not null default 'original' check (kind in ('original', 'processed')),
  file_name text not null check (char_length(file_name) between 1 and 255),
  storage_path text,
  sha256 text check (sha256 ~ '^[0-9a-f]{64}$'),
  sample_rate integer check (sample_rate > 0),
  channels smallint check (channels > 0),
  duration_seconds numeric(10, 2) check (duration_seconds >= 0),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  foreign key (meeting_id, user_id) references public.meetings (id, user_id) on delete cascade
);

-- 5. transcript_segments
create table public.transcript_segments (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid(),
  meeting_id uuid not null,
  segment_number integer not null check (segment_number > 0),
  start_seconds numeric(10, 3) not null check (start_seconds >= 0),
  end_seconds numeric(10, 3) not null,
  original_text text not null,
  corrected_text text,
  language text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  check (end_seconds >= start_seconds),
  unique (meeting_id, segment_number),
  unique (id, meeting_id, user_id),
  foreign key (meeting_id, user_id) references public.meetings (id, user_id) on delete cascade
);

-- 6. keywords
create table public.keywords (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  keyword text not null check (char_length(btrim(keyword)) between 1 and 120),
  canonical text not null check (char_length(btrim(canonical)) between 1 and 200),
  category text not null check (category in
    ('technical', 'name', 'abbreviation', 'deadline', 'condition', 'action',
     'decision', 'negation', 'correction', 'suggestion', 'general')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, keyword),
  unique (id, user_id)
);

-- 7. keyword_aliases
create table public.keyword_aliases (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid(),
  keyword_id uuid not null,
  alias text not null check (char_length(btrim(alias)) between 1 and 200),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (keyword_id, alias),
  foreign key (keyword_id, user_id) references public.keywords (id, user_id) on delete cascade
);

-- 8. keyword_matches (canonical is copied so history survives dictionary edits)
create table public.keyword_matches (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid(),
  meeting_id uuid not null,
  segment_id uuid not null,
  keyword_id uuid,
  canonical text not null,
  matched_text text not null,
  match_type text not null check (match_type in ('exact', 'fuzzy')),
  confidence numeric(5, 2) not null check (confidence between 0 and 100),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  foreign key (segment_id, meeting_id, user_id)
    references public.transcript_segments (id, meeting_id, user_id) on delete cascade,
  foreign key (keyword_id, user_id)
    references public.keywords (id, user_id) on delete set null (keyword_id)
);

-- 9. summaries (version is assigned by a trigger; older versions are kept)
create table public.summaries (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid(),
  meeting_id uuid not null,
  version integer not null default 0 check (version > 0),
  provider text not null check (provider in ('claude', 'ollama', 'demo')),
  model text not null default '',
  executive_summary text not null,
  content jsonb not null default '{}' check (jsonb_typeof(content) = 'object'),
  review_status text not null default 'pending'
    check (review_status in ('pending', 'reviewed', 'rejected')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (meeting_id, version),
  unique (id, meeting_id, user_id),
  foreign key (meeting_id, user_id) references public.meetings (id, user_id) on delete cascade
);

-- 10. decisions
create table public.decisions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid(),
  meeting_id uuid not null,
  summary_id uuid not null,
  text text not null check (btrim(text) <> ''),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (id, meeting_id, user_id),
  foreign key (summary_id, meeting_id, user_id)
    references public.summaries (id, meeting_id, user_id) on delete cascade
);

-- 11. action_items (null owner or deadline means "unspecified")
create table public.action_items (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid(),
  meeting_id uuid not null,
  summary_id uuid not null,
  task text not null check (btrim(task) <> ''),
  owner text,
  deadline text,
  condition text,
  status text not null default 'open' check (status in ('open', 'done', 'cancelled')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (id, meeting_id, user_id),
  foreign key (summary_id, meeting_id, user_id)
    references public.summaries (id, meeting_id, user_id) on delete cascade
);

-- 12. evidence (links a claim to a transcript segment)
create table public.evidence (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid(),
  meeting_id uuid not null,
  summary_id uuid not null,
  segment_id uuid not null,
  decision_id uuid,
  action_item_id uuid,
  claim_type text not null check (claim_type in
    ('summary', 'discussion', 'decision', 'action', 'condition', 'suggestion', 'question')),
  claim_text text not null,
  reference_valid boolean not null default false,
  human_status text not null default 'pending'
    check (human_status in ('pending', 'confirmed', 'rejected')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  check (num_nonnulls(decision_id, action_item_id) <= 1),
  foreign key (summary_id, meeting_id, user_id)
    references public.summaries (id, meeting_id, user_id) on delete cascade,
  foreign key (segment_id, meeting_id, user_id)
    references public.transcript_segments (id, meeting_id, user_id) on delete cascade,
  foreign key (decision_id, meeting_id, user_id)
    references public.decisions (id, meeting_id, user_id) on delete cascade,
  foreign key (action_item_id, meeting_id, user_id)
    references public.action_items (id, meeting_id, user_id) on delete cascade
);

-- 13. approvals (valid only while both hashes still match the document)
create table public.approvals (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid(),
  meeting_id uuid not null,
  summary_id uuid not null,
  document_hash text not null check (document_hash ~ '^[0-9a-f]{64}$'),
  recipients_hash text not null check (recipients_hash ~ '^[0-9a-f]{64}$'),
  status text not null default 'pending'
    check (status in ('pending', 'approved', 'rejected', 'invalidated')),
  approved_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  check (status <> 'approved' or approved_at is not null),
  unique (id, meeting_id, user_id),
  foreign key (summary_id, meeting_id, user_id)
    references public.summaries (id, meeting_id, user_id) on delete cascade
);

-- 14. sharing_logs (append only)
create table public.sharing_logs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid(),
  meeting_id uuid not null,
  approval_id uuid not null,
  channel text not null check (channel in ('email', 'whatsapp')),
  recipient text not null check (btrim(recipient) <> ''),
  status text not null check (status in ('prepared', 'confirmed', 'failed')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  foreign key (approval_id, meeting_id, user_id)
    references public.approvals (id, meeting_id, user_id) on delete cascade
);

-- 15. evaluation_results
create table public.evaluation_results (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  meeting_id uuid,
  experiment text not null,
  method text not null check (method in ('A', 'B', 'C', 'D')),
  dataset_split text not null check (dataset_split in ('development', 'held_out')),
  metrics jsonb not null check (jsonb_typeof(metrics) = 'object'),
  settings jsonb not null default '{}' check (jsonb_typeof(settings) = 'object'),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  foreign key (meeting_id, user_id)
    references public.meetings (id, user_id) on delete set null (meeting_id)
);

-- Indexes for foreign keys, Row Level Security and common queries.
create index on public.meetings (user_id, meeting_date desc);
create index on public.participants (meeting_id, user_id);
create index on public.participants (user_id);
create index on public.audio_files (meeting_id, user_id);
create index on public.audio_files (user_id);
create index on public.transcript_segments (user_id);
create index on public.keyword_aliases (user_id);
create index on public.keyword_matches (meeting_id);
create index on public.keyword_matches (segment_id);
create index on public.keyword_matches (keyword_id);
create index on public.keyword_matches (user_id);
create index on public.summaries (user_id);
create index on public.decisions (summary_id);
create index on public.decisions (user_id);
create index on public.action_items (summary_id);
create index on public.action_items (user_id);
create index on public.evidence (summary_id);
create index on public.evidence (segment_id);
create index on public.evidence (decision_id);
create index on public.evidence (action_item_id);
create index on public.evidence (user_id);
create index on public.approvals (summary_id);
create index on public.approvals (user_id, status);
create index on public.sharing_logs (approval_id);
create index on public.sharing_logs (user_id);
create index on public.evaluation_results (user_id);
create index on public.evaluation_results (meeting_id);

-- Summary version control: lock the meeting, then take the next number.
create function private.set_summary_version() returns trigger
language plpgsql set search_path = '' as $$
begin
  perform 1 from public.meetings where id = new.meeting_id for update;
  select coalesce(max(version), 0) + 1 into new.version
    from public.summaries where meeting_id = new.meeting_id;
  return new;
end $$;

create trigger set_summary_version before insert on public.summaries
  for each row execute function private.set_summary_version();

-- Create a profile for each new user.
create function private.handle_new_user() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.profiles (id, full_name)
  values (new.id, left(coalesce(new.raw_user_meta_data ->> 'full_name', ''), 120));
  return new;
end $$;

create trigger on_auth_user_created after insert on auth.users
  for each row execute function private.handle_new_user();

revoke execute on all functions in schema private from public, anon, authenticated;

-- Row Level Security, privileges and updated_at for every table.
do $$
declare
  t text;
  owner_column text;
begin
  foreach t in array array[
    'profiles', 'meetings', 'participants', 'audio_files', 'transcript_segments',
    'keywords', 'keyword_aliases', 'keyword_matches', 'summaries', 'decisions',
    'action_items', 'evidence', 'approvals', 'sharing_logs', 'evaluation_results']
  loop
    owner_column := case when t = 'profiles' then 'id' else 'user_id' end;
    execute format('alter table public.%I enable row level security', t);
    execute format('revoke all on public.%I from anon, authenticated', t);
    execute format('create trigger set_updated_at before update on public.%I
      for each row execute function private.set_updated_at()', t);
    execute format('create policy "Owners can read" on public.%I for select
      to authenticated using ((select auth.uid()) = %I)', t, owner_column);
    execute format('grant select on public.%I to authenticated', t);

    if t <> 'profiles' then
      execute format('create policy "Owners can insert" on public.%I for insert
        to authenticated with check ((select auth.uid()) = user_id)', t);
      execute format('grant insert on public.%I to authenticated', t);
    end if;
    if t <> 'sharing_logs' then
      execute format('create policy "Owners can update" on public.%I for update
        to authenticated using ((select auth.uid()) = %I)
        with check ((select auth.uid()) = %I)', t, owner_column, owner_column);
      execute format('grant update on public.%I to authenticated', t);
    end if;
    if t not in ('profiles', 'sharing_logs') then
      execute format('create policy "Owners can delete" on public.%I for delete
        to authenticated using ((select auth.uid()) = user_id)', t);
      execute format('grant delete on public.%I to authenticated', t);
    end if;
  end loop;
end $$;

commit;
