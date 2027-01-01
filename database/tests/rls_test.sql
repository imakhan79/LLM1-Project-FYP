-- Row Level Security test. It always ends with an error, which rolls back all changes.
do $$
declare
  a uuid := gen_random_uuid(); b uuid := gen_random_uuid();
  m uuid; v1 int; v2 int; n int; blocked boolean;
begin
  insert into auth.users (id, email, raw_user_meta_data) values
    (a, 'a@test.invalid', '{"full_name":"A"}'), (b, 'b@test.invalid', '{}');
  select count(*) into n from public.profiles where id in (a, b);
  if n <> 2 then raise exception 'FAILED: profiles were not created'; end if;

  set local role authenticated;
  perform set_config('request.jwt.claims', json_build_object('sub', a, 'role', 'authenticated')::text, true);
  insert into public.meetings (title) values ('Test') returning id into m;
  insert into public.transcript_segments (meeting_id, segment_number, start_seconds, end_seconds, original_text)
    values (m, 1, 0, 5.5, 'پی سی بی testing');
  insert into public.summaries (meeting_id, provider, executive_summary) values (m, 'demo', 'x') returning version into v1;
  insert into public.summaries (meeting_id, provider, executive_summary) values (m, 'demo', 'y') returning version into v2;
  if (v1, v2) <> (1, 2) then raise exception 'FAILED: summary versions are %, %', v1, v2; end if;
  select count(*) into n from public.meetings;
  if n <> 1 then raise exception 'FAILED: the owner sees % meetings', n; end if;

  perform set_config('request.jwt.claims', json_build_object('sub', b, 'role', 'authenticated')::text, true);
  select (select count(*) from public.meetings) + (select count(*) from public.transcript_segments)
    + (select count(*) from public.summaries) into n;
  if n <> 0 then raise exception 'FAILED: another user can read % rows', n; end if;
  update public.meetings set title = 'changed' where id = m; get diagnostics n = row_count;
  if n <> 0 then raise exception 'FAILED: another user can update'; end if;
  delete from public.meetings where id = m; get diagnostics n = row_count;
  if n <> 0 then raise exception 'FAILED: another user can delete'; end if;

  blocked := false;
  begin insert into public.participants (meeting_id, name) values (m, 'x');
  exception when foreign_key_violation then blocked := true; end;
  if not blocked then raise exception 'FAILED: another user can attach rows'; end if;

  blocked := false;
  begin insert into public.meetings (title, user_id) values ('x', a);
  exception when insufficient_privilege then blocked := true; end;
  if not blocked then raise exception 'FAILED: ownership can be faked'; end if;

  raise exception 'RLS TEST PASSED (everything was rolled back)';
end $$;
