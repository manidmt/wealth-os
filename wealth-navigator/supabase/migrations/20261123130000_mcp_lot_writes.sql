-- Edición de lotes de compra desde el MCP: list (lectura), update, delete y
-- replace. Mismo modelo que 20261123120000_mcp_portfolio_writes.sql: funciones
-- security definer con permiso can_write_portfolio, vista previa por defecto
-- (savepoint deshecho) y registro en portfolio_change_log.

-- Lectura de lotes para la cuenta lectora (solo SELECT, como el resto).
drop policy if exists "Position lots: granted readers can view" on public.position_lots;
create policy "Position lots: granted readers can view"
  on public.position_lots for select to authenticated
  using (exists (
    select 1 from public.data_readers r
    where r.reader_id = auth.uid() and r.owner_id = position_lots.user_id
  ));

-- Posición + sus lotes, para el antes/después de las operaciones con lotes.
create or replace function public._mcp_position_with_lots(p_id uuid)
returns jsonb language sql stable security definer set search_path = public as $$
  select _mcp_position_json(p_id) || jsonb_build_object('lot_rows', coalesce((
    select jsonb_agg(jsonb_build_object(
             'id', l.id, 'date', l.date, 'quantity', l.quantity, 'price', l.price,
             'notes', l.notes, 'from_plan', l.plan_contribution_id is not null)
           order by l.date, l.created_at)
    from position_lots l where l.position_id = p_id), '[]'::jsonb));
$$;

create or replace function public.mcp_update_lot(
  p_owner uuid,
  p_lot_id uuid,
  p_changes jsonb,
  p_confirm boolean default false
) returns jsonb language plpgsql security definer set search_path = public as $$
declare
  v_lot position_lots%rowtype;
  v_before jsonb;
  v_after jsonb;
  v_key text;
  v_qty numeric;
  v_price numeric;
  v_date date;
begin
  perform _mcp_assert_portfolio_writer(p_owner);
  if p_changes is null or jsonb_typeof(p_changes) <> 'object' or p_changes = '{}'::jsonb then
    raise exception 'No hay cambios que aplicar';
  end if;
  for v_key in select jsonb_object_keys(p_changes) loop
    if not v_key = any(array['date', 'quantity', 'price', 'notes']) then
      raise exception 'Campo no editable en un lote: % (permitidos: date, quantity, price, notes)', v_key;
    end if;
  end loop;

  select * into v_lot from position_lots where id = p_lot_id and user_id = p_owner for update;
  if not found then raise exception 'No existe ese lote'; end if;
  if v_lot.plan_contribution_id is not null and p_changes ? 'date' then
    raise exception 'Este lote viene de una aportación del plan: su fecha se cambia desde Planning';
  end if;

  v_qty := coalesce((p_changes->>'quantity')::numeric, v_lot.quantity);
  v_price := coalesce((p_changes->>'price')::numeric, v_lot.price);
  v_date := coalesce((p_changes->>'date')::date, v_lot.date);
  perform _mcp_validate_purchase(v_date, v_qty, v_price);

  perform 1 from portfolio_positions where id = v_lot.position_id for update;
  v_before := _mcp_position_with_lots(v_lot.position_id);

  begin
    update position_lots set
      date = v_date, quantity = v_qty, price = v_price,
      notes = case when p_changes ? 'notes' then _mcp_clean(p_changes->>'notes', 500) else notes end
    where id = p_lot_id;

    -- Igual que useUpdateLot en la app: la aportación del plan sigue al lote.
    if v_lot.plan_contribution_id is not null then
      update plan_contributions set price = v_price, units = v_qty, actual_amount = v_qty * v_price
      where id = v_lot.plan_contribution_id;
    end if;

    perform _mcp_recompute_position(v_lot.position_id);
    v_after := _mcp_position_with_lots(v_lot.position_id);
    if not p_confirm then raise exception using errcode = 'MCP01', message = 'preview'; end if;

    insert into portfolio_change_log (owner_id, actor_id, operation, position_id, before, after)
    values (p_owner, auth.uid(), 'update_lot', v_lot.position_id, v_before, v_after);
  exception when sqlstate 'MCP01' then
    null;
  end;

  return jsonb_build_object('applied', p_confirm, 'before', v_before, 'after', v_after);
end $$;

create or replace function public.mcp_delete_lot(
  p_owner uuid,
  p_lot_id uuid,
  p_confirm boolean default false
) returns jsonb language plpgsql security definer set search_path = public as $$
declare
  v_lot position_lots%rowtype;
  v_before jsonb;
  v_after jsonb;
begin
  perform _mcp_assert_portfolio_writer(p_owner);
  select * into v_lot from position_lots where id = p_lot_id and user_id = p_owner for update;
  if not found then raise exception 'No existe ese lote'; end if;
  if v_lot.plan_contribution_id is not null then
    raise exception 'Este lote viene de una aportación del plan: edítalo o bórralo desde Planning';
  end if;
  if not exists (select 1 from position_lots where position_id = v_lot.position_id and id <> p_lot_id) then
    raise exception 'Es el único lote de la posición: usa replace_lots para sustituirlo o delete_position para borrarla';
  end if;

  perform 1 from portfolio_positions where id = v_lot.position_id for update;
  v_before := _mcp_position_with_lots(v_lot.position_id);

  begin
    delete from position_lots where id = p_lot_id;
    perform _mcp_recompute_position(v_lot.position_id);
    v_after := _mcp_position_with_lots(v_lot.position_id);
    if not p_confirm then raise exception using errcode = 'MCP01', message = 'preview'; end if;

    insert into portfolio_change_log (owner_id, actor_id, operation, position_id, before, after)
    values (p_owner, auth.uid(), 'delete_lot', v_lot.position_id, v_before, v_after);
  exception when sqlstate 'MCP01' then
    null;
  end;

  return jsonb_build_object('applied', p_confirm, 'before', v_before, 'after', v_after);
end $$;

-- Sustituye todos los lotes de una posición por los dados (p. ej. para cuadrar
-- con el extracto del broker). p_lots: [{"date": "YYYY-MM-DD", "quantity": n, "price": n, "notes": "..."}].
create or replace function public.mcp_replace_lots(
  p_owner uuid,
  p_position_id uuid,
  p_lots jsonb,
  p_confirm boolean default false
) returns jsonb language plpgsql security definer set search_path = public as $$
declare
  v_before jsonb;
  v_after jsonb;
  v_item jsonb;
  v_key text;
begin
  perform _mcp_assert_portfolio_writer(p_owner);
  if p_lots is null or jsonb_typeof(p_lots) <> 'array' or jsonb_array_length(p_lots) = 0 then
    raise exception 'Indica al menos un lote';
  end if;
  if jsonb_array_length(p_lots) > 50 then raise exception 'Como máximo 50 lotes'; end if;
  for v_item in select jsonb_array_elements(p_lots) loop
    if jsonb_typeof(v_item) <> 'object' then raise exception 'Cada lote debe ser un objeto'; end if;
    for v_key in select jsonb_object_keys(v_item) loop
      if not v_key = any(array['date', 'quantity', 'price', 'notes']) then
        raise exception 'Campo no válido en un lote: % (permitidos: date, quantity, price, notes)', v_key;
      end if;
    end loop;
    perform _mcp_validate_purchase((v_item->>'date')::date, (v_item->>'quantity')::numeric, (v_item->>'price')::numeric);
  end loop;

  perform 1 from portfolio_positions where id = p_position_id and user_id = p_owner for update;
  if not found then raise exception 'No existe esa posición'; end if;
  if exists (select 1 from position_lots where position_id = p_position_id and plan_contribution_id is not null) then
    raise exception 'La posición tiene lotes que vienen de aportaciones del plan: corrígelos uno a uno con update_lot';
  end if;
  v_before := _mcp_position_with_lots(p_position_id);

  begin
    delete from position_lots where position_id = p_position_id;
    insert into position_lots (user_id, position_id, date, quantity, price, notes)
    select p_owner, p_position_id, (e->>'date')::date, (e->>'quantity')::numeric, (e->>'price')::numeric,
           coalesce(_mcp_clean(e->>'notes', 500), 'Registrado por el asistente')
    from jsonb_array_elements(p_lots) e;
    perform _mcp_recompute_position(p_position_id);

    v_after := _mcp_position_with_lots(p_position_id);
    if not p_confirm then raise exception using errcode = 'MCP01', message = 'preview'; end if;

    insert into portfolio_change_log (owner_id, actor_id, operation, position_id, before, after)
    values (p_owner, auth.uid(), 'replace_lots', p_position_id, v_before, v_after);
  exception when sqlstate 'MCP01' then
    null;
  end;

  return jsonb_build_object('applied', p_confirm, 'before', v_before, 'after', v_after);
end $$;

revoke execute on function public._mcp_position_with_lots(uuid) from public, anon, authenticated;

revoke execute on function
  public.mcp_update_lot(uuid, uuid, jsonb, boolean),
  public.mcp_delete_lot(uuid, uuid, boolean),
  public.mcp_replace_lots(uuid, uuid, jsonb, boolean)
from public, anon;

grant execute on function
  public.mcp_update_lot(uuid, uuid, jsonb, boolean),
  public.mcp_delete_lot(uuid, uuid, boolean),
  public.mcp_replace_lots(uuid, uuid, jsonb, boolean)
to authenticated;
