# AgencyPilot dashboard

Next.js 16 (App Router, Cache Components, Tailwind). See the main [README](../README.md#the-dashboard).

```bash
npm install
npm run dev        # http://localhost:3000, needs the API on BACKEND_URL (default http://localhost:8000)
npm run build      # production build (standalone output, used by the Dockerfile)
```

Environment: `BACKEND_URL` (API base URL), `COOKIE_SECURE` (defaults to true in production).
