begin;

do $$
declare
  target_table text;
  date_type text;
begin
  foreach target_table in array array['total_daily_usage', 'model_daily_usage']
  loop
    select data_type into date_type
      from information_schema.columns
      where table_schema = 'public' and table_name = target_table
        and column_name = 'record_date';

    if date_type = 'date' then
      continue;
    end if;
    if date_type is distinct from 'text'
       and date_type is distinct from 'character varying' then
      raise exception 'Unexpected record_date type in public.%: %', target_table, date_type;
    end if;

    execute format(
      'alter table public.%I alter column record_date type date using record_date::date',
      target_table
    );
  end loop;
end;
$$;

commit;
