-- Watchlist ("En el radar / favoritos") de cartera y políticas de lectura/escritura MCP.
--
-- Incluye:
--   1. Tabla watchlist_items con RLS por propietario (user_id = auth.uid()) y
--      lectura SELECT para lectores autorizados en data_readers (servidor MCP).
--   2. Política SELECT en allocation_settings para lectores autorizados del MCP,
--      necesaria para que get_rebalance_proposal lea los pesos objetivo del usuario.
--   3. Funciones SECURITY DEFINER opcionales para gestión de watchlist desde MCP
--      con rastro en portfolio_change_log.

create table if not exists public.watchlist_items (
  id               uuid primary key default gen_random_uuid(),
  user_id          uuid not null references auth.users(id) on delete cascade,
  ticker           text not null check (btrim(ticker) <> ''),
  name             text not null check (btrim(name) <> ''),
  asset_class      text not null default 'stock'
                     check (asset_class in ('stock', 'etf', 'crypto', 'fund', 'bond', 'gold', 'other')),
  target_buy_price numeric check (target_buy_price is null or target_buy_price > 0),
  currency         text not null default 'USD' check (currency ~ '^[A-Z]{3}$'),
  notes            text,
  cik              text check (cik is null or cik ~ '^\d{1,10}$'),
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  unique (user_id, ticker)
);

create index if not exists watchlist_items_user_idx
  on public.watchlist_items (user_id, ticker);

alter table public.watchlist_items enable row level security;

drop policy if exists "Watchlist items: users can view own" on public.watchlist_items;
create policy "Watchlist items: users can view own"
  on public.watchlist_items for select to authenticated
  using (auth.uid() = user_id);

drop policy if exists "Watchlist items: users can insert own" on public.watchlist_items;
create policy "Watchlist items: users can insert own"
  on public.watchlist_items for insert to authenticated
  with check (auth.uid() = user_id);

drop policy if exists "Watchlist items: users can update own" on public.watchlist_items;
create policy "Watchlist items: users can update own"
  on public.watchlist_items for update to authenticated
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

drop policy if exists "Watchlist items: users can delete own" on public.watchlist_items;
create policy "Watchlist items: users can delete own"
  on public.watchlist_items for delete to authenticated
  using (auth.uid() = user_id);

drop policy if exists "Watchlist items: granted readers can view" on public.watchlist_items;
create policy "Watchlist items: granted readers can view"
  on public.watchlist_items for select to authenticated
  using (exists (
    select 1 from public.data_readers r
    where r.reader_id = auth.uid() and r.owner_id = watchlist_items.user_id
  ));

drop trigger if exists watchlist_items_set_updated_at on public.watchlist_items;
create trigger watchlist_items_set_updated_at
  before update on public.watchlist_items
  for each row execute function public.set_updated_at();

-- Permite a la cuenta lectora del MCP consultar los pesos objetivo core-satélite.
do $$
begin
  if to_regclass('public.allocation_settings') is not null then
    execute 'drop policy if exists "Allocation settings: granted readers can view" on public.allocation_settings';
    execute $pol$
      create policy "Allocation settings: granted readers can view"
        on public.allocation_settings for select to authenticated
        using (exists (
          select 1 from public.data_readers r
          where r.reader_id = auth.uid() and r.owner_id = allocation_settings.user_id
        ))
    $pol$;
  end if;
end $$;

-- ─── Operaciones MCP sobre watchlist ──────────────────────────────────────────

create or replace function public.mcp_upsert_watchlist_item(
  p_owner uuid,
  p_ticker text,
  p_name text default null,
  p_asset_class text default 'stock',
  p_target_buy_price numeric default null,
  p_currency text default 'USD',
  p_notes text default null,
  p_cik text default null,
  p_confirm boolean default true
) returns jsonb language plpgsql security definer set search_path = public as $$
declare
  v_ticker text := upper(_mcp_clean(p_ticker, 20));
  v_name text := coalesce(_mcp_clean(p_name, 120), v_ticker);
  v_class text := lower(coalesce(_mcp_clean(p_asset_class, 20), 'stock'));
  v_currency text := upper(coalesce(_mcp_clean(p_currency, 3), 'USD'));
  v_cik text := _mcp_clean(p_cik, 10);
  v_before jsonb;
  v_after jsonb;
  v_id uuid;
begin
  perform _mcp_assert_portfolio_writer(p_owner);
  if v_ticker is null then raise exception 'Falta el ticker'; end if;
  if v_class not in ('stock', 'etf', 'crypto', 'fund', 'bond', 'gold', 'other') then
    raise exception 'asset_class no válida: %', p_asset_class;
  end if;
  if v_currency !~ '^[A-Z]{3}$' then raise exception 'Divisa no válida: %', p_currency; end if;
  if p_target_buy_price is not null and p_target_buy_price <= 0 then
    raise exception 'El precio objetivo debe ser mayor que 0';
  end if;
  if v_cik is not null then
    v_cik := regexp_replace(v_cik, '^0+', '');
    if v_cik = '' then v_cik := '0'; end if;
    if v_cik !~ '^\d{1,10}$' then raise exception 'CIK no válido: %', p_cik; end if;
    v_cik := lpad(v_cik, 10, '0');
  end if;

  select to_jsonb(w) - 'user_id' into v_before
  from watchlist_items w where w.user_id = p_owner and w.ticker = v_ticker;

  begin
    insert into watchlist_items (user_id, ticker, name, asset_class, target_buy_price, currency, notes, cik)
    values (p_owner, v_ticker, v_name, v_class, p_target_buy_price, v_currency, _mcp_clean(p_notes, 500), v_cik)
    on conflict (user_id, ticker) do update set
      name             = coalesce(_mcp_clean(p_name, 120), watchlist_items.name),
      asset_class      = coalesce(nullif(lower(btrim(p_asset_class)), ''), watchlist_items.asset_class),
      target_buy_price = p_target_buy_price,
      currency         = v_currency,
      notes            = case when p_notes is not null then _mcp_clean(p_notes, 500) else watchlist_items.notes end,
      cik              = coalesce(v_cik, watchlist_items.cik)
    returning id into v_id;

    select to_jsonb(w) - 'user_id' into v_after
    from watchlist_items w where w.id = v_id;

    if not p_confirm then raise exception using errcode = 'MCP01', message = 'preview'; end if;

    insert into portfolio_change_log (owner_id, actor_id, operation, position_id, before, after)
    values (p_owner, auth.uid(), 'upsert_watchlist_item', v_id, v_before, v_after);
  exception when sqlstate 'MCP01' then
    null;
  end;

  return jsonb_build_object('applied', p_confirm, 'before', v_before, 'after', v_after);
end $$;

create or replace function public.mcp_delete_watchlist_item(
  p_owner uuid,
  p_ticker text,
  p_confirm boolean default true
) returns jsonb language plpgsql security definer set search_path = public as $$
declare
  v_ticker text := upper(_mcp_clean(p_ticker, 20));
  v_before jsonb;
  v_id uuid;
begin
  perform _mcp_assert_portfolio_writer(p_owner);
  if v_ticker is null then raise exception 'Falta el ticker'; end if;

  select w.id, to_jsonb(w) - 'user_id' into v_id, v_before
  from watchlist_items w where w.user_id = p_owner and w.ticker = v_ticker for update;
  if not found then raise exception 'No existe % en la watchlist', v_ticker; end if;

  if p_confirm then
    delete from watchlist_items where id = v_id;
    insert into portfolio_change_log (owner_id, actor_id, operation, position_id, before, after)
    values (p_owner, auth.uid(), 'delete_watchlist_item', v_id, v_before, null);
  end if;

  return jsonb_build_object('applied', p_confirm, 'before', v_before, 'after', null);
end $$;

revoke execute on function
  public.mcp_upsert_watchlist_item(uuid, text, text, text, numeric, text, text, text, boolean),
  public.mcp_delete_watchlist_item(uuid, text, boolean)
from public, anon;

grant execute on function
  public.mcp_upsert_watchlist_item(uuid, text, text, text, numeric, text, text, text, boolean),
  public.mcp_delete_watchlist_item(uuid, text, boolean)
to authenticated;
