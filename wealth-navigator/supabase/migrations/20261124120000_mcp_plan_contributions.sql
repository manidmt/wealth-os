-- Aportaciones de los planes de inversión desde el MCP.
--
-- Lectura: la cuenta lectora puede ver planes y aportaciones (solo SELECT).
-- Escritura: mcp_record_plan_contribution, con el mismo modelo que
-- 20261123120000_mcp_portfolio_writes.sql (permiso can_write_portfolio, vista
-- previa por defecto deshecha con un savepoint, registro en portfolio_change_log).

drop policy if exists "Investment plans: granted readers can view" on public.investment_plans;
create policy "Investment plans: granted readers can view"
  on public.investment_plans for select to authenticated
  using (exists (
    select 1 from public.data_readers r
    where r.reader_id = auth.uid() and r.owner_id = investment_plans.user_id
  ));

drop policy if exists "Plan contributions: granted readers can view" on public.plan_contributions;
create policy "Plan contributions: granted readers can view"
  on public.plan_contributions for select to authenticated
  using (exists (
    select 1 from public.data_readers r
    where r.reader_id = auth.uid() and r.owner_id = plan_contributions.user_id
  ));

create or replace function public._mcp_contribution_json(p_plan uuid, p_date date)
returns jsonb language sql stable security definer set search_path = public as $$
  select jsonb_build_object(
    'month', to_char(c.date, 'YYYY-MM'), 'planned_amount', c.planned_amount,
    'actual_amount', c.actual_amount, 'price', c.price, 'units', c.units)
  from plan_contributions c where c.plan_id = p_plan and c.date = p_date;
$$;

-- Registra (o corrige) la aportación de un mes. Igual que "Registrar aportación"
-- en Planning: una aportación por plan y mes, y su lote en la posición vinculada.
-- A diferencia de la app, también crea el lote para meses pasados si p_add_lot
-- (la vista previa enseña la posición antes/después para detectar duplicados).
-- No crea posiciones: si el plan no está vinculado hay que pasar p_position_id.
create or replace function public.mcp_record_plan_contribution(
  p_owner uuid,
  p_plan_id uuid,
  p_month text,
  p_amount numeric,
  p_price numeric default null,
  p_add_lot boolean default true,
  p_position_id uuid default null,
  p_confirm boolean default false
) returns jsonb language plpgsql security definer set search_path = public as $$
declare
  v_plan investment_plans%rowtype;
  v_date date;
  v_units numeric;
  v_position uuid;
  v_contribution uuid;
  v_existing_lot uuid;
  v_before jsonb;
  v_after jsonb;
  v_pos_before jsonb;
  v_pos_after jsonb;
  v_linked boolean := false;
begin
  perform _mcp_assert_portfolio_writer(p_owner);

  if p_month is null or p_month !~ '^\d{4}-(0[1-9]|1[0-2])$' then
    raise exception 'Mes no válido: % (formato YYYY-MM)', p_month;
  end if;
  v_date := (p_month || '-01')::date;
  if v_date > date_trunc('month', now() at time zone 'Europe/Madrid')::date then
    raise exception 'No se pueden registrar aportaciones de meses futuros';
  end if;
  if p_amount is null or p_amount <= 0 then raise exception 'El importe debe ser mayor que 0'; end if;
  if p_price is not null and p_price <= 0 then raise exception 'El precio debe ser mayor que 0'; end if;
  if p_add_lot and p_price is null then
    raise exception 'Para añadir el lote a la cartera hace falta el precio (o usa add_lot=false)';
  end if;
  v_units := case when p_price is not null then p_amount / p_price end;

  select * into v_plan from investment_plans where id = p_plan_id and user_id = p_owner for update;
  if not found then raise exception 'No existe ese plan'; end if;

  v_position := v_plan.portfolio_position_id;
  if p_position_id is not null then
    if v_position is not null and v_position <> p_position_id then
      raise exception 'El plan ya está vinculado a otra posición: cámbialo desde Planning';
    end if;
    perform 1 from portfolio_positions where id = p_position_id and user_id = p_owner;
    if not found then raise exception 'No existe esa posición'; end if;
    v_linked := v_position is null;
    v_position := p_position_id;
  end if;
  if p_add_lot and v_position is null then
    raise exception 'El plan "%" no está vinculado a ninguna posición: indica la posición (position) o usa add_lot=false', v_plan.name;
  end if;

  if v_position is not null then
    perform 1 from portfolio_positions where id = v_position for update;
    v_pos_before := _mcp_position_json(v_position);
  end if;
  v_before := jsonb_build_object(
    'plan', v_plan.name,
    'contribution', _mcp_contribution_json(p_plan_id, v_date),
    'position', v_pos_before);

  begin
    if v_linked then
      update investment_plans set portfolio_position_id = v_position where id = p_plan_id;
    end if;

    insert into plan_contributions (user_id, plan_id, date, planned_amount, actual_amount, price, units)
    values (p_owner, p_plan_id, v_date, coalesce(v_plan.amount, p_amount), p_amount, p_price, v_units)
    on conflict (plan_id, date) do update
      set actual_amount = excluded.actual_amount, price = excluded.price, units = excluded.units
    returning id into v_contribution;

    -- El lote sigue a la aportación: si ya tenía uno se corrige en vez de duplicarlo.
    select id into v_existing_lot from position_lots where plan_contribution_id = v_contribution limit 1;
    if v_existing_lot is not null then
      if p_price is not null then
        update position_lots set quantity = v_units, price = p_price where id = v_existing_lot;
        perform _mcp_recompute_position((select position_id from position_lots where id = v_existing_lot));
      end if;
    elsif p_add_lot then
      insert into position_lots (user_id, position_id, plan_contribution_id, date, quantity, price, notes)
      values (p_owner, v_position, v_contribution, v_date, v_units, p_price, 'Aportación del plan (asistente)');
      perform _mcp_recompute_position(v_position);
    end if;

    if v_position is not null then v_pos_after := _mcp_position_json(v_position); end if;
    v_after := jsonb_build_object(
      'plan', v_plan.name,
      'contribution', _mcp_contribution_json(p_plan_id, v_date),
      'position', v_pos_after,
      'linked_plan_to_position', v_linked,
      'lot', case when v_existing_lot is not null then 'updated' when p_add_lot then 'created' else 'none' end);
    if not p_confirm then raise exception using errcode = 'MCP01', message = 'preview'; end if;

    insert into portfolio_change_log (owner_id, actor_id, operation, position_id, before, after)
    values (p_owner, auth.uid(), 'record_plan_contribution', v_position, v_before, v_after);
  exception when sqlstate 'MCP01' then
    null;
  end;

  return jsonb_build_object('applied', p_confirm, 'before', v_before, 'after', v_after);
end $$;

revoke execute on function public._mcp_contribution_json(uuid, date) from public, anon, authenticated;
revoke execute on function public.mcp_record_plan_contribution(uuid, uuid, text, numeric, numeric, boolean, uuid, boolean)
  from public, anon;
grant execute on function public.mcp_record_plan_contribution(uuid, uuid, text, numeric, numeric, boolean, uuid, boolean)
  to authenticated;
