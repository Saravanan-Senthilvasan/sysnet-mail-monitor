# SYSNET ONE | Mail Monitoring Centre

Monorepo with a React/Vite dashboard in `frontend/` and a Python API in `backend/` for a local Phase 1 workflow prototype. The UI presents mailbox metadata, a consolidated pending queue, explicit acknowledgement, supervisor reopen, audit history, and a read-only TV view.

See [the internal UAT deployment specification](docs/uat-demo-deployment-specification.md) for suggested datacenter sizing, network access, configuration, and deployment steps.

## Local development

Requirements: Node.js 20.19+ (or 22.12+), Python 3.11+, and Docker Engine/Desktop for the local PostgreSQL container. A separately managed PostgreSQL server can be used instead of Docker.

In PowerShell, from the repository root, create the Python environment and install backend dependencies:

```powershell
Copy-Item backend\.env.example backend\.env
Copy-Item frontend\.env.example frontend\.env
# Configure Entra app IDs in both environment files; replace the local PostgreSQL password in backend\.env.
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

Vite proxies `/api` requests to the Python service. The interactive OpenAPI page is available at `http://127.0.0.1:8000/docs`. PostgreSQL runs locally through `docker-compose.yml`; `backend/.env` is ignored by Git. Run frontend checks from `frontend\` with `npm run lint` and `npm run build`; run backend unit tests from the repository root with `python -m unittest discover -s backend\tests` (the workflow tests use an isolated SQLite database).

The API uses the PostgreSQL `mail_monitor` schema. Apply schema changes with Alembic before starting the API. The service no longer seeds or simulates messages; its database starts empty. Entra sign-in and API token validation are implemented; live mailbox ingestion is still pending.

## Configuration and release boundary

The handover defines separate configured source mailboxes, independent message records per mailbox, and explicit acknowledgement by a named portal user. An Outlook reply does not acknowledge a delivery. The current backend models each delivery against its source mailbox and the UI retains the manual acknowledgement action.

### Microsoft Entra setup

Register two single-tenant applications in the organization's Entra tenant:

1. **API app:** expose a delegated API scope named `access_as_user`; set `ENTRA_API_AUDIENCE` to this API app's client ID (the expected `aud` claim) and grant the SPA delegated permission to the API scope.
2. **SPA app:** add the local redirect URI `http://localhost:5173` and the internal UAT URL as Single-page application redirect URIs. Configure delegated permission for the API scope. Do not create a client secret for the SPA.
3. Set `ENTRA_TENANT_ID`, `ENTRA_API_AUDIENCE`, and `ENTRA_API_SCOPE` in the protected backend environment. Set `VITE_ENTRA_TENANT_ID`, `VITE_ENTRA_CLIENT_ID`, `VITE_ENTRA_API_SCOPE`, and (if needed) `VITE_ENTRA_REDIRECT_URI` in `frontend/.env` before building. The `VITE_` values are public client configuration, not secrets.

The API verifies RS256 signatures using the tenant's Microsoft OpenID signing keys and validates issuer, audience, tenant, token version, expiry, and delegated scope. It applies database-backed mailbox grants using the signed tenant/object ID and group IDs: each request is restricted to its permitted mailbox and actions. Engineer and supervisor access is mailbox-scoped; engineer history is limited to the engineer's own actions, while supervisors can view history in their assigned scope. Audit records retain the immutable Entra object ID. Group grants apply only when Entra includes the `groups` claim in the API access token; group-overage resolution is not implemented, so use direct-user grants until that is addressed. The grant migration is present, but grant provisioning/admin workflows and Graph ingestion are not implemented; until grants are provisioned, the API denies mailbox data access. API credentials and signing secrets are never placed in the browser. Startup intentionally refuses `APP_ENV=production` until Microsoft Graph ingestion, mailbox authorization, and operational controls are implemented. Do not connect real mailboxes yet.

The Outlook action opens a provider `webLink` only when one is returned by the API. Otherwise it shows the exact mailbox, sender, subject, and received time for a manual Outlook search; opening or replying to a message never acknowledges it. A named engineer or supervisor must explicitly acknowledge in the portal after reviewing the original message. Message export is unavailable until a scoped, audited export endpoint is implemented. Email bodies and attachments are not stored.
