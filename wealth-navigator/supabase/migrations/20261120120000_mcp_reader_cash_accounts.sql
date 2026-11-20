-- El servidor MCP (cuenta lectora) también puede leer los saldos de efectivo,
-- para responder "¿cuánto tengo sin invertir?" y dar el mismo patrimonio que el
-- dashboard. Solo SELECT, igual que movements y portfolio_positions.
drop policy if exists "Cash accounts: granted readers can view" on public.cash_accounts;
create policy "Cash accounts: granted readers can view"
  on public.cash_accounts for select to authenticated
  using (exists (
    select 1 from public.data_readers r
    where r.reader_id = auth.uid() and r.owner_id = cash_accounts.user_id
  ));
