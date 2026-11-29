begin;

alter table public.total_daily_usage
  add column if not exists billed_credits double precision,
  add column if not exists collected_at timestamptz;

alter table public.total_daily_usage enable row level security;
alter table public.model_daily_usage enable row level security;
revoke all privileges on table public.total_daily_usage, public.model_daily_usage
  from public, anon, authenticated;
grant select, insert, update, delete
  on table public.total_daily_usage, public.model_daily_usage to service_role;

create or replace function public.save_copilot_usage(p_username text, p_snapshots jsonb)
returns integer
language plpgsql
security invoker
set search_path = ''
as $$
declare
  snapshot record;
  saved_count integer := 0;
begin
  for snapshot in
    select *
    from pg_catalog.jsonb_to_recordset(p_snapshots) as entry(
      record_date date, collected_at timestamptz, billed_credits double precision,
      included_credits double precision, used_credits double precision,
      remaining_credits double precision, models jsonb
    )
    order by entry.record_date
  loop
    if snapshot.billed_credits is null or
       pg_catalog.jsonb_typeof(snapshot.models) is distinct from 'object' then
      raise exception 'Invalid Copilot usage snapshot';
    end if;

    -- Lock the day's total row before replacing that day's model rows.
    insert into public.total_daily_usage as stored (
      record_date, username, billed_credits, collected_at,
      included_credits, used_credits, remaining_credits
    ) values (
      snapshot.record_date, p_username, snapshot.billed_credits, snapshot.collected_at,
      coalesce(snapshot.included_credits, 0), coalesce(snapshot.used_credits, 0),
      coalesce(snapshot.remaining_credits, 0)
    )
    on conflict (record_date, username) do update set
      billed_credits = excluded.billed_credits,
      collected_at = excluded.collected_at,
      included_credits = coalesce(snapshot.included_credits, stored.included_credits),
      used_credits = coalesce(snapshot.used_credits, stored.used_credits),
      remaining_credits = coalesce(snapshot.remaining_credits, stored.remaining_credits)
    where
      (excluded.collected_at is null and stored.billed_credits is null)
      or (excluded.collected_at is not null and
          (stored.collected_at is null or excluded.collected_at > stored.collected_at));

    if found then
      delete from public.model_daily_usage
        where record_date = snapshot.record_date and username = p_username;
      insert into public.model_daily_usage (record_date, username, model_name, used_credits)
        select snapshot.record_date, p_username, model.key, model.value::double precision
        from pg_catalog.jsonb_each_text(snapshot.models) as model;
      saved_count := saved_count + 1;
    end if;
  end loop;
  return saved_count;
end;
$$;

revoke all on function public.save_copilot_usage(text, jsonb) from public, anon, authenticated;
grant execute on function public.save_copilot_usage(text, jsonb) to service_role;

commit;
