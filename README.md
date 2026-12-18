# SYSNET ONE | Mail Monitoring Centre

Monorepo with a React/Vite dashboard in `frontend/` and a Python API in `backend/` for a local Phase 1 workflow prototype. The UI presents mailbox metadata, a consolidated pending queue, explicit acknowledgement, supervisor reopen, audit history, and a read-only TV view.

See [the internal UAT deployment specification](docs/uat-demo-deployment-specification.md) for suggested datacenter sizing, network access, configuration, and deployment steps.

## Local development

Requirements: Node.js 20.19+ (or 22.12+), Python 3.11+, and Docker Engine/Desktop for the local PostgreSQL container. A separately managed PostgreSQL server can be used instead of Docker.

In PowerShell, from the repository root, create the Python environment and install backend dependencies:

```powershell
Copy-Item backend\.env.example backend\.env
Copy-Item frontend\.env.example frontend\.env
# Configure PostgreSQL in backend\.env. For temporary local login, set AUTH_MODE=local
# and VITE_AUTH_MODE=local, then set the local credentials in backend\.env.
docker compose --env-file backend\.env up -d postgres
python -m venv backend\.venv
backend\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
```

In the first terminal, start the API:

```powershell
Set-Location backend
python -m alembic upgrade head
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000 --env-file .env
```

In a second terminal, from the repository root, install frontend dependencies and start Vite:

```powershell
Set-Location frontend
npm install
npm run dev
```

For approved Microsoft 365 mailboxes, copy `backend\.env.worker.example` to `backend\.env.worker`, set its private database URL and ingestion-app credentials, then start the independent sync worker from `backend\`:

```powershell
Set-Location backend
python -m app.graph_sync
```

The worker loads only `.env.worker`, separate from the API's `.env`, and processes enabled rows in `mail_monitor.graph_sync_cursors`. Provision each mailbox and folder through the approved database onboarding process, including an explicit `initial_sync_from` timestamp and an approved acknowledgement SLA. The first delta sync is bounded to that timestamp; subsequent syncs resume from the opaque Graph delta link. Use a single worker instance (a PostgreSQL advisory lock prevents a second concurrent worker). Never place the ingestion secret in the API environment or frontend configuration.

Vite proxies `/api` requests to the Python service. The interactive OpenAPI page is available at `http://127.0.0.1:8000/docs`. PostgreSQL runs locally through `docker-compose.yml`; `backend/.env` is ignored by Git. Run frontend checks from `frontend\` with `npm run lint` and `npm run build`; run backend unit tests from the repository root with `python -m unittest discover -s backend\tests` (the workflow tests use an isolated SQLite database).

The API uses the PostgreSQL `mail_monitor` schema. Apply schema changes with Alembic before starting the API. The service no longer seeds or simulates messages; its database starts empty. Entra sign-in, API token validation, explicit acknowledgement/audit, and a configurable Graph delta-sync worker are implemented. Mailbox onboarding/grant provisioning, alert delivery, Exchange Application RBAC validation, and production operational controls remain outstanding.

## Configuration and release boundary

The handover defines separate configured source mailboxes, independent message records per mailbox, and explicit acknowledgement by a named portal user. An Outlook reply does not acknowledge a delivery. The current backend models each delivery against its source mailbox and the UI retains the manual acknowledgement action.

### Temporary local development login

When an Entra tenant is not available, use the temporary local login only for development:

1. In `backend/.env`, set `APP_ENV=development` and `AUTH_MODE=local`. Set `LOCAL_AUTH_USERNAME`, `LOCAL_AUTH_PASSWORD`, and `LOCAL_AUTH_SIGNING_KEY`; use a private password and a random signing key of at least 32 bytes. Generate a key with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
2. In `frontend/.env`, set `VITE_AUTH_MODE=local`. Entra values are not needed in this mode.
3. Restart the API and Vite after changing either environment file. Bind the API to `127.0.0.1` and do not expose this mode to other users or networks.

The local login issues a short-lived signed token and maps the configured username to a stable local-only identity; it does not use or require an Entra tenant UUID. **Mailbox grants are still enforced**. The local identity has no mailbox access until matching grants exist, and this mode does not add mailbox data or provide an authorization bypass. The local auth endpoint refuses to run unless `APP_ENV=development`; use Entra for UAT and production.

### Microsoft Entra setup

Register two single-tenant applications in the organization's Entra tenant:

1. **API app:** expose a delegated API scope named `access_as_user`; set `ENTRA_API_AUDIENCE` to this API app's client ID (the expected `aud` claim) and grant the SPA delegated permission to the API scope.
2. **SPA app:** add the local redirect URI `http://localhost:5173` and the internal UAT URL as Single-page application redirect URIs. Configure delegated permission for the API scope. Do not create a client secret for the SPA.
3. Set `ENTRA_TENANT_ID`, `ENTRA_API_AUDIENCE`, and `ENTRA_API_SCOPE` in the protected backend environment. Set `VITE_ENTRA_TENANT_ID`, `VITE_ENTRA_CLIENT_ID`, `VITE_ENTRA_API_SCOPE`, and (if needed) `VITE_ENTRA_REDIRECT_URI` in `frontend/.env` before building. The `VITE_` values are public client configuration, not secrets.

The API verifies RS256 signatures using the tenant's Microsoft OpenID signing keys and validates issuer, audience, tenant, token version, expiry, and delegated scope. It applies database-backed mailbox grants using the signed tenant/object ID and group IDs: each request is restricted to its permitted mailbox and actions. Engineer and supervisor access is mailbox-scoped; engineer history is limited to the engineer's own actions, while supervisors can view history in their assigned scope. Audit records retain the immutable Entra object ID. Group grants apply only when Entra includes the `groups` claim in the API access token; group-overage resolution is not implemented, so use direct-user grants until that is addressed. The grant migration is present, but grant provisioning/admin workflows remain outstanding; until grants are provisioned, the API denies mailbox data access. The ingestion worker uses a separate confidential application credential and stores only selected metadata, not message bodies or attachments. Configure it only after mailbox scope, initial-sync dates, and SLA policy are approved. Startup intentionally refuses `APP_ENV=production` until remaining mailbox authorization and operational controls are implemented.

The Outlook action opens a provider `webLink` only when one is returned by the API. Otherwise it shows the exact mailbox, sender, subject, and received time for a manual Outlook search; opening or replying to a message never acknowledges it. A named engineer or supervisor must explicitly acknowledge in the portal after reviewing the original message. Message export is unavailable until a scoped, audited export endpoint is implemented. Email bodies and attachments are not stored.
