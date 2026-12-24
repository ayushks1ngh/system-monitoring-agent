# SMA dashboard

Next.js dashboard for the System Monitoring Agent. The browser only talks to this app;
`app/api/v1/[...path]/route.ts` forwards requests to the monitoring API and adds the key.

| Variable | Purpose | Default |
|---|---|---|
| `SMA_API_URL` | Region plane URL | Port 8888 on the same machine |
| `SMA_USER_API_KEY` | API key sent to the region plane (server-side only) | none |
| `DASHBOARD_PASSWORD` | Login password, with any user name. Required except under `npm run dev` | none |

```bash
npm ci
npm run dev
```

The login is HTTP Basic auth, so put TLS in front before exposing it to a network.
