# Wealth OS

A personal finance and investment tracking app: expense/income tracking, portfolio positions with per-purchase lots, and a DCA-style investment planning module, backed by Supabase. Portfolio incluye vista de asignación core-satélite (pesos objetivo, tope de satélites, colchón de emergencia y reparto de aportaciones) y pestaña «En radar» (watchlist con precios objetivo), además de radar MCP de mercado/SEC EDGAR (`8-K`/`10-Q`/`10-K`) y propuestas deterministas de rebalanceo con impacto fiscal FIFO español.

- `wealth-navigator/` — frontend (Vite + React + TanStack + Supabase). Originally sourced from `manidmt/wealth-navigator`.
- `wealth-agent/` — FastAPI chat assistant over the app's financial data (fork of `LCabelloC/wealth-agent`).
  Also hosts an MCP server (`app/mcp_server.py`) that exposes the same data read-only to local AI assistants.

## Stack
- **Frontend:** Vite, React, TanStack (Router/Query), Radix UI, Tailwind CSS, Supabase (Postgres, Auth, Edge Functions).
- **Agent:** FastAPI, OpenAI, Supabase (Python client), pandas.

## Development
- Frontend: `cd wealth-navigator && npm install && npm run dev`
- Agent: `cd wealth-agent && uvicorn app.main:app --host 127.0.0.1 --port 8001`

Both services expect their own `.env` file (Supabase URL/keys, and — for the agent — an OpenAI API key). See each subproject for the specific variables it reads.

## License
MIT — see [LICENSE](LICENSE).
