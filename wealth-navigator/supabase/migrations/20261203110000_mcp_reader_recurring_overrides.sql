-- Permite a la cuenta lectora del servidor MCP consultar las correcciones de gastos
-- recurrentes (recurring_expense_overrides) para que el cálculo de Cashflow Runway
-- aplique exactamente los mismos importes/ocultaciones que la aplicación web.

do $$
begin
  if to_regclass('public.recurring_expense_overrides') is not null then
    execute 'drop policy if exists "Recurring overrides: granted readers can view" on public.recurring_expense_overrides';
    execute $pol$
      create policy "Recurring overrides: granted readers can view"
        on public.recurring_expense_overrides for select to authenticated
        using (exists (
          select 1 from public.data_readers r
          where r.reader_id = auth.uid() and r.owner_id = recurring_expense_overrides.user_id
        ))
    $pol$;
  end if;
end $$;
