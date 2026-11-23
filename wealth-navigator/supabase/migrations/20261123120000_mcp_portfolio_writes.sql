-- Escritura de cartera desde el servidor MCP, de forma acotada.
--
-- La cuenta lectora del MCP sigue SIN políticas de escritura sobre las tablas:
-- solo puede cambiar la cartera a través de estas funciones, que comprueban un
-- permiso explícito (data_readers.can_write_portfolio, apagado por defecto),
-- validan cada dato y dejan rastro en portfolio_change_log.
--
-- Todas las funciones funcionan en dos pasos: con p_confirm = false (por defecto)
-- hacen el cambio dentro de un savepoint, devuelven el antes/después y lo
-- deshacen; con p_confirm = true lo aplican y lo registran.

alter table public.data_readers
  add column if not exists can_write_portfolio boolean not null default false;

create table if not exists public.portfolio_change_log (
  id          uuid primary key default gen_random_uuid(),
  owner_id    uuid not null references auth.users(id) on delete cascade,
  actor_id    uuid references auth.users(id) on delete set null,
  operation   text not null,
  position_id uuid,
  before      jsonb,
  after       jsonb,
  created_at  timestamptz not null default now()
);

create index if not exists portfolio_change_log_owner_idx
  on public.portfolio_change_log (owner_id, created_at desc);

alter table public.portfolio_change_log enable row level security;

-- El dueño puede consultar su historial; nadie escribe directamente (solo las
-- funciones security definer de abajo).
drop policy if exists "Portfolio change log: owner can view" on public.portfolio_change_log;
create policy "Portfolio change log: owner can view"
  on public.portfolio_change_log for select to authenticated
  using (auth.uid() = owner_id);

-- ─── Utilidades internas ──────────────────────────────────────────────────────

create or replace function public._mcp_assert_portfolio_writer(p_owner uuid)
returns void language plpgsql stable security definer set search_path = public as $$
begin
  if auth.uid() is null or not exists (
    select 1 from data_readers
    where reader_id = auth.uid() and owner_id = p_owner and can_write_portfolio
  ) then
    raise exception 'Sin permiso para modificar la cartera de este usuario';
  end if;
end $$;

create or replace function public._mcp_position_json(p_id uuid)
returns jsonb language sql stable security definer set search_path = public as $$
  select jsonb_build_object(
    'id', p.id, 'asset_name', p.asset_name, 'ticker', p.ticker, 'isin', p.isin,
    'asset_type', p.asset_type, 'platform', p.platform, 'currency', p.currency,
    'quantity', p.quantity, 'avg_cost', p.avg_cost, 'current_price', p.current_price,
    'notes', p.notes,
    'lots', (select count(*) from position_lots l where l.position_id = p.id)
  )
  from portfolio_positions p where p.id = p_id;
$$;

-- Misma regla que aggregateLots() en la app: cantidad = suma de lotes y coste
-- medio = media ponderada por cantidad.
create or replace function public._mcp_recompute_position(p_id uuid)
returns void language sql security definer set search_path = public as $$
  update portfolio_positions p set
    quantity = coalesce(a.qty, 0),
    avg_cost = case when coalesce(a.qty, 0) > 0 then a.cost / a.qty else 0 end
  from (select sum(quantity) qty, sum(quantity * price) cost
        from position_lots where position_id = p_id) a
  where p.id = p_id;
$$;

create or replace function public._mcp_validate_purchase(p_date date, p_quantity numeric, p_price numeric)
returns void language plpgsql immutable as $$
begin
  if p_quantity is null or p_quantity <= 0 then raise exception 'La cantidad debe ser mayor que 0'; end if;
  if p_price is null or p_price <= 0 then raise exception 'El precio debe ser mayor que 0'; end if;
  if p_date is null then raise exception 'Falta la fecha de la compra'; end if;
end $$;

create or replace function public._mcp_clean(p text, p_max int)
returns text language sql immutable as $$
  select nullif(left(btrim(p), p_max), '');
$$;

-- ─── Operaciones ──────────────────────────────────────────────────────────────

create or replace function public.mcp_create_position(
  p_owner uuid,
  p_asset_name text,
  p_asset_type public.asset_type,
  p_ticker text default null,
  p_isin text default null,
  p_platform text default null,
  p_currency text default 'EUR',
  p_current_price numeric default null,
  p_notes text default null,
  p_purchase_date date default null,
  p_purchase_quantity numeric default null,
  p_purchase_price numeric default null,
  p_confirm boolean default false
) returns jsonb language plpgsql security definer set search_path = public as $$
declare
  v_id uuid;
  v_after jsonb;
  v_name text := _mcp_clean(p_asset_name, 120);
  v_currency text := upper(coalesce(_mcp_clean(p_currency, 3), 'EUR'));
  v_has_purchase boolean := p_purchase_quantity is not null or p_purchase_price is not null or p_purchase_date is not null;
begin
  perform _mcp_assert_portfolio_writer(p_owner);
  if v_name is null then raise exception 'Falta el nombre del activo'; end if;
  if v_currency !~ '^[A-Z]{3}$' then raise exception 'Divisa no válida: %', p_currency; end if;
  if p_current_price is not null and p_current_price < 0 then raise exception 'El precio actual no puede ser negativo'; end if;
  if v_has_purchase then perform _mcp_validate_purchase(p_purchase_date, p_purchase_quantity, p_purchase_price); end if;
  if exists (
    select 1 from portfolio_positions
    where user_id = p_owner and (
      lower(asset_name) = lower(v_name)
      or (_mcp_clean(p_ticker, 20) is not null and upper(ticker) = upper(_mcp_clean(p_ticker, 20)))
      or (_mcp_clean(p_isin, 12) is not null and upper(isin) = upper(_mcp_clean(p_isin, 12)))
    )
  ) then
    raise exception 'Ya existe una posición con ese nombre, ticker o ISIN: usa add_purchase';
  end if;

  begin
    insert into portfolio_positions
      (user_id, asset_name, ticker, isin, asset_type, platform, currency, quantity, avg_cost, current_price, notes)
    values
      (p_owner, v_name, upper(_mcp_clean(p_ticker, 20)), upper(_mcp_clean(p_isin, 12)), p_asset_type,
       _mcp_clean(p_platform, 60), v_currency, 0, 0,
       coalesce(p_current_price, p_purchase_price, 0), _mcp_clean(p_notes, 500))
    returning id into v_id;

    if v_has_purchase then
      insert into position_lots (user_id, position_id, date, quantity, price, notes)
      values (p_owner, v_id, p_purchase_date, p_purchase_quantity, p_purchase_price, 'Registrado por el asistente');
      perform _mcp_recompute_position(v_id);
    end if;

    v_after := _mcp_position_json(v_id);
    if not p_confirm then raise exception using errcode = 'MCP01', message = 'preview'; end if;

    insert into portfolio_change_log (owner_id, actor_id, operation, position_id, before, after)
    values (p_owner, auth.uid(), 'create_position', v_id, null, v_after);
  exception when sqlstate 'MCP01' then
    null;  -- vista previa: el savepoint ya ha deshecho el alta
  end;

  return jsonb_build_object('applied', p_confirm, 'before', null, 'after', v_after);
end $$;

create or replace function public.mcp_add_purchase(
  p_owner uuid,
  p_position_id uuid,
  p_date date,
  p_quantity numeric,
  p_price numeric,
  p_notes text default null,
  p_confirm boolean default false
) returns jsonb language plpgsql security definer set search_path = public as $$
declare
  v_before jsonb;
  v_after jsonb;
  v_pos portfolio_positions%rowtype;
begin
  perform _mcp_assert_portfolio_writer(p_owner);
  perform _mcp_validate_purchase(p_date, p_quantity, p_price);
  select * into v_pos from portfolio_positions where id = p_position_id and user_id = p_owner for update;
  if not found then raise exception 'No existe esa posición'; end if;
  v_before := _mcp_position_json(p_position_id);

  begin
    -- Una posición sin lotes guardaría su cantidad solo en la propia fila; se
    -- conserva como lote de ajuste para que el recálculo no la pierda.
    if not exists (select 1 from position_lots where position_id = p_position_id) and v_pos.quantity > 0 then
      insert into position_lots (user_id, position_id, date, quantity, price, notes)
      values (p_owner, p_position_id, v_pos.created_at::date, v_pos.quantity,
              greatest(v_pos.avg_cost, 0.00000001), 'Ajuste inicial');
    end if;

    insert into position_lots (user_id, position_id, date, quantity, price, notes)
    values (p_owner, p_position_id, p_date, p_quantity, p_price,
            coalesce(_mcp_clean(p_notes, 500), 'Registrado por el asistente'));
    perform _mcp_recompute_position(p_position_id);

    v_after := _mcp_position_json(p_position_id);
    if not p_confirm then raise exception using errcode = 'MCP01', message = 'preview'; end if;

    insert into portfolio_change_log (owner_id, actor_id, operation, position_id, before, after)
    values (p_owner, auth.uid(), 'add_purchase', p_position_id, v_before,
            v_after || jsonb_build_object('purchase', jsonb_build_object(
              'date', p_date, 'quantity', p_quantity, 'price', p_price)));
  exception when sqlstate 'MCP01' then
    null;
  end;

  return jsonb_build_object('applied', p_confirm, 'before', v_before, 'after', v_after);
end $$;

create or replace function public.mcp_update_position(
  p_owner uuid,
  p_position_id uuid,
  p_changes jsonb,
  p_confirm boolean default false
) returns jsonb language plpgsql security definer set search_path = public as $$
declare
  v_before jsonb;
  v_after jsonb;
  v_key text;
  v_allowed text[] := array['asset_name','ticker','isin','asset_type','platform','currency',
                            'current_price','notes','quantity','avg_cost'];
  v_has_lots boolean;
begin
  perform _mcp_assert_portfolio_writer(p_owner);
  if p_changes is null or jsonb_typeof(p_changes) <> 'object' or p_changes = '{}'::jsonb then
    raise exception 'No hay cambios que aplicar';
  end if;
  for v_key in select jsonb_object_keys(p_changes) loop
    if not v_key = any(v_allowed) then
      raise exception 'Campo no editable: % (permitidos: %)', v_key, array_to_string(v_allowed, ', ');
    end if;
  end loop;

  perform 1 from portfolio_positions where id = p_position_id and user_id = p_owner for update;
  if not found then raise exception 'No existe esa posición'; end if;
  v_before := _mcp_position_json(p_position_id);
  v_has_lots := (v_before->>'lots')::int > 0;

  if v_has_lots and (p_changes ? 'quantity' or p_changes ? 'avg_cost') then
    raise exception 'Esta posición tiene lotes de compra: la cantidad y el coste medio salen de ellos. Corrige el lote en la app';
  end if;
  if p_changes ? 'asset_name' and _mcp_clean(p_changes->>'asset_name', 120) is null then
    raise exception 'El nombre no puede quedar vacío';
  end if;
  if p_changes ? 'currency' and upper(coalesce(p_changes->>'currency', '')) !~ '^[A-Z]{3}$' then
    raise exception 'Divisa no válida';
  end if;
  if (p_changes ? 'current_price' and (p_changes->>'current_price')::numeric < 0)
     or (p_changes ? 'quantity' and (p_changes->>'quantity')::numeric < 0)
     or (p_changes ? 'avg_cost' and (p_changes->>'avg_cost')::numeric < 0) then
    raise exception 'Precio, cantidad y coste no pueden ser negativos';
  end if;

  begin
    update portfolio_positions set
      asset_name    = case when p_changes ? 'asset_name' then _mcp_clean(p_changes->>'asset_name', 120) else asset_name end,
      ticker        = case when p_changes ? 'ticker' then upper(_mcp_clean(p_changes->>'ticker', 20)) else ticker end,
      isin          = case when p_changes ? 'isin' then upper(_mcp_clean(p_changes->>'isin', 12)) else isin end,
      asset_type    = case when p_changes ? 'asset_type' then (p_changes->>'asset_type')::public.asset_type else asset_type end,
      platform      = case when p_changes ? 'platform' then _mcp_clean(p_changes->>'platform', 60) else platform end,
      currency      = case when p_changes ? 'currency' then upper(p_changes->>'currency') else currency end,
      current_price = case when p_changes ? 'current_price' then (p_changes->>'current_price')::numeric else current_price end,
      notes         = case when p_changes ? 'notes' then _mcp_clean(p_changes->>'notes', 500) else notes end,
      quantity      = case when p_changes ? 'quantity' then (p_changes->>'quantity')::numeric else quantity end,
      avg_cost      = case when p_changes ? 'avg_cost' then (p_changes->>'avg_cost')::numeric else avg_cost end
    where id = p_position_id;

    v_after := _mcp_position_json(p_position_id);
    if not p_confirm then raise exception using errcode = 'MCP01', message = 'preview'; end if;

    insert into portfolio_change_log (owner_id, actor_id, operation, position_id, before, after)
    values (p_owner, auth.uid(), 'update_position', p_position_id, v_before, v_after);
  exception when sqlstate 'MCP01' then
    null;
  end;

  return jsonb_build_object('applied', p_confirm, 'before', v_before, 'after', v_after);
end $$;

create or replace function public.mcp_delete_position(
  p_owner uuid,
  p_position_id uuid,
  p_confirm boolean default false
) returns jsonb language plpgsql security definer set search_path = public as $$
declare
  v_before jsonb;
begin
  perform _mcp_assert_portfolio_writer(p_owner);
  perform 1 from portfolio_positions where id = p_position_id and user_id = p_owner for update;
  if not found then raise exception 'No existe esa posición'; end if;
  if exists (select 1 from position_lots where position_id = p_position_id and plan_contribution_id is not null)
     or exists (select 1 from investment_plans where portfolio_position_id = p_position_id) then
    raise exception 'Esta posición está ligada a un plan de inversión: bórrala desde la app';
  end if;

  v_before := _mcp_position_json(p_position_id)
    || jsonb_build_object('lot_rows', (select coalesce(jsonb_agg(to_jsonb(l) - 'user_id'), '[]'::jsonb)
                                      from position_lots l where l.position_id = p_position_id));

  if p_confirm then
    delete from portfolio_positions where id = p_position_id;
    insert into portfolio_change_log (owner_id, actor_id, operation, position_id, before, after)
    values (p_owner, auth.uid(), 'delete_position', p_position_id, v_before, null);
  end if;

  return jsonb_build_object('applied', p_confirm, 'before', v_before, 'after', null);
end $$;

-- Las utilidades internas no se exponen por la API; las operaciones solo a
-- usuarios autenticados (y dentro comprueban el permiso de escritura).
revoke execute on function
  public._mcp_assert_portfolio_writer(uuid),
  public._mcp_position_json(uuid),
  public._mcp_recompute_position(uuid),
  public._mcp_validate_purchase(date, numeric, numeric),
  public._mcp_clean(text, int)
from public, anon, authenticated;

revoke execute on function
  public.mcp_create_position(uuid, text, public.asset_type, text, text, text, text, numeric, text, date, numeric, numeric, boolean),
  public.mcp_add_purchase(uuid, uuid, date, numeric, numeric, text, boolean),
  public.mcp_update_position(uuid, uuid, jsonb, boolean),
  public.mcp_delete_position(uuid, uuid, boolean)
from public, anon;

grant execute on function
  public.mcp_create_position(uuid, text, public.asset_type, text, text, text, text, numeric, text, date, numeric, numeric, boolean),
  public.mcp_add_purchase(uuid, uuid, date, numeric, numeric, text, boolean),
  public.mcp_update_position(uuid, uuid, jsonb, boolean),
  public.mcp_delete_position(uuid, uuid, boolean)
to authenticated;
