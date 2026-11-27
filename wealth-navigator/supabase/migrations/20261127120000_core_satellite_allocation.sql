-- Asignación core-satélite: clasificación de posiciones y cuentas de efectivo,
-- más tabla de ajustes por usuario.

alter table public.portfolio_positions
  add column if not exists alloc_role text check (alloc_role in ('core', 'satellite')),
  add column if not exists alloc_sleeve text check (alloc_sleeve in ('rv', 'rf', 'gold', 'btc')),
  add column if not exists frozen boolean not null default false,
  add column if not exists btc_proxy boolean not null default false,
  add constraint portfolio_positions_core_requires_sleeve
    check (alloc_role is distinct from 'core' or alloc_sleeve is not null);

alter table public.cash_accounts
  add column if not exists cash_role text not null default 'liquidity'
    check (cash_role in ('emergency', 'liquidity', 'excluded'));

create table public.allocation_settings (
  user_id uuid primary key references auth.users(id) on delete cascade,
  target_rv numeric not null default 65,
  target_rf numeric not null default 10,
  target_gold numeric not null default 12,
  target_btc numeric not null default 13,
  satellite_cap_pct numeric not null default 15,
  emergency_target_eur numeric not null default 9000,
  band_pts numeric not null default 5,
  ritual_month int not null default 1 check (ritual_month between 1 and 12),
  updated_at timestamptz not null default now()
);

alter table public.allocation_settings enable row level security;

create policy "Allocation settings: users can view own"
  on public.allocation_settings for select to authenticated
  using (auth.uid() = user_id);

create policy "Allocation settings: users can insert own"
  on public.allocation_settings for insert to authenticated
  with check (auth.uid() = user_id);

create policy "Allocation settings: users can update own"
  on public.allocation_settings for update to authenticated
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

create trigger allocation_settings_set_updated_at
  before update on public.allocation_settings
  for each row execute function public.set_updated_at();
