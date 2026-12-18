# SYSNET ONE Mail Monitoring Centre
## Internal UAT Deployment Specification

**Status:** Initial sizing and deployment guidance; Graph ingestion is implemented but not yet configured or approved for UAT
**Scope:** Internal UAT for individually configured Microsoft 365 source mailboxes  
**Last updated:** 17 December 2026

> This specification follows the developer handover. It describes a future UAT deployment in the organization's private datacenter and is not a production-readiness approval. Entra sign-in, token validation, and a configurable Microsoft Graph delta-sync worker are implemented; mailbox/grant provisioning and production controls are not.

## 1. What this deployment runs

The application has two independently deployable parts:

- **Frontend:** React/Vite application, built into static files and served by an internal web server.
- **Backend:** FastAPI service, which exposes the dashboard, mailbox, delivery, and audit APIs.
- **Sync worker:** A separately run Python process that polls configured Graph folder delta cursors and writes delivery metadata to PostgreSQL.

The frontend sends `/api` requests through the web server to the backend. The backend uses PostgreSQL under the `mail_monitor` schema. The intended connector monitors each approved source mailbox directly, with an independent identity and synchronization cursor per mailbox/folder. Each mailbox's provider message ID remains scoped to that mailbox. The selected display policy is metadata-only: do not retrieve or store message bodies, attachments, or full headers.

### Requirements taken from the developer handover

- Connect to each approved source mailbox directly through Microsoft Graph using a separate confidential ingestion application with Exchange Online Application RBAC restricted to the approved mailbox scope.
- Use the source mailbox's provider `receivedDateTime` as the original receipt time and preserve mailbox/provider message identity; do not infer source mailbox from forwarding prefixes.
- A delivery received in two monitored mailboxes is two independent tracking records.
- A message being opened, marked read, moved, archived, or replied to in Outlook is **not** acknowledgement. A named engineer or supervisor must explicitly acknowledge the delivery in the portal.
- Entra user permissions are scoped by mailbox and action. The ingestion app's mailbox permissions do not grant engineers Outlook access.
- Display and store only approved message metadata. Do not fetch bodies, attachments, or full headers.
- The database starts empty; synthetic seed data and simulation controls have been removed.

### Current implementation boundary

- Per-mailbox/folder Graph delta reconciliation is implemented in a separate worker; Graph change notifications/subscriptions, Exchange Application RBAC validation, mailbox onboarding, and alert delivery are **not implemented yet**.
- The worker requests only `id`, `subject`, `from`, `receivedDateTime`, `isRead`, and `webLink`; it does not fetch message bodies, attachments, or full headers. It uses immutable Graph message IDs, preserves pending deliveries if a message is removed from a folder, and stores each folder's opaque delta link in PostgreSQL.
- An initial sync requires an explicit `initial_sync_from` timestamp per folder and filters the initial delta to that time. [Microsoft Graph's message delta documentation](https://learn.microsoft.com/en-us/graph/delta-query-messages) specifies a 5,000-message cap for this filter; validate the selected date and mailbox volume before onboarding. Do not assume the initial backfill is complete if the chosen range could exceed that cap.
- Start exactly one worker instance. A PostgreSQL advisory lock refuses a concurrent worker; a worker failure is visible in mailbox health and sync logs.
- Entra sign-in and API JWT validation are implemented. A migration adds per-mailbox user/group grants with action permissions, and API routes filter mailbox data/actions using those grants.
- A temporary username/password authentication mode exists only for local development (`APP_ENV=development`). It is not suitable for UAT or production; use Microsoft Entra for shared environments.
- Grant provisioning/admin workflows are not implemented. Until mailbox grants are configured, protected API routes deny access; an Entra sign-in alone does not grant mail visibility.
- Group grants currently require group IDs in the signed API access-token `groups` claim. Group-overage resolution is not implemented, so provision direct-user grants for now or complete and validate group-claim handling before relying on group grants.
- Manual acknowledgement remains the required workflow. The app does not infer acknowledgement from Outlook activity or replies.
- Client-side exports were removed because the handover requires separately authorized and audited exports; no audited export endpoint is implemented.
- The source no longer seeds or simulates messages. A freshly migrated database remains empty until approved mailboxes and folder cursors are provisioned and the worker is configured.
- The 15-minute SLA still requires business approval and a source-specific policy configuration.
- `APP_ENV=production` deliberately prevents startup until Microsoft Graph integration, mailbox authorization, and operational controls are implemented.
- No scale, availability, recovery-time, or recovery-point targets have been benchmarked or approved.

**Do not publish this application to the public internet. Keep UAT access restricted to approved internal users and use approved secret storage.**

## 2. Recommended UAT topology

For initial UAT, use one Linux VM and keep the API and database private to that host:

```text
Office users
    |
    | HTTPS 443 (internal DNS and certificate)
    v
Internal reverse proxy / static web server
    |-- /             -> frontend/dist
    `-- /api/*        -> 127.0.0.1:8000
                              |
                              `-- FastAPI -> PostgreSQL (mail_monitor schema)
```

The Vite development server (`npm run dev`, normally port 5173) is for development only; do not expose it as the UAT website. Build the frontend and serve its `dist/` output through the internal reverse proxy. Deploy only after mailbox cursors, mailbox grants, Graph permissions, and Entra tenant/app configuration are reviewed; the application has no seeded mailbox data.

### Suggested initial VM sizing

| Resource | Minimum for a small UAT | Recommended starting point |
|---|---:|---:|
| CPU | 2 vCPU | 4 vCPU |
| Memory | 4 GB RAM | 8 GB RAM |
| Disk | 40 GB SSD | 80 GB SSD |
| Operating system | Supported 64-bit Linux | Ubuntu Server 24.04 LTS |
| Application instances | 1 | 1 |
| Expected use | Small internal test group | UAT, low concurrency |

These are planning estimates, not measured capacity requirements. The prototype has not been load-tested. Revisit sizing after the expected concurrent user count and test workload are known.

### Database

PostgreSQL is the project runtime database. The mail-monitor tables live in the `mail_monitor` schema within one database, consistent with the handover's modular-monolith direction.

- Use the organization's managed PostgreSQL service for shared UAT where available. For local development, `docker-compose.yml` provides PostgreSQL 16 bound to loopback.
- Allow port 5432 only from the API host or local development machine. Keep database credentials in the organization's secret manager for shared environments.
- Apply schema changes with Alembic (`python -m alembic upgrade head`) before starting/upgrading the API. Migrations are not run automatically during application startup.
- The identity applying migrations needs permission to create/own the `mail_monitor` schema and tables. For shared UAT, give the runtime API identity only the database/schema privileges it needs; local Compose uses one development role for convenience.
- Keep the database on a persistent volume and verify backup/restore. Do not treat the local Compose volume as a backup.
- A starting point for a separate UAT database VM is 2 vCPU, 4 GB RAM, and 40 GB SSD, subject to local PostgreSQL standards.
- SQLite is retained only for isolated unit tests and optional one-off local development; it is not the shared UAT database.

## 3. Runtime and network requirements

### Software

| Component | Requirement |
|---|---|
| Python | 3.11 or newer |
| API packages | Installed from `backend/requirements.txt` in a dedicated virtual environment |
| Node.js | 20.19+ or 22.12+ for frontend dependency installation/build |
| Frontend packages | Installed with `npm ci` from `frontend/` using the committed lockfile |
| Reverse proxy | Organization-approved Nginx, IIS, or equivalent; must serve static files and proxy `/api/` |
| Time zone data | IANA time-zone database available to Python when using `REPORT_TIMEZONE` |

Node.js is required on the build workstation/CI runner. It is not required on the runtime VM if only the built frontend assets are deployed.

### Ports and firewall rules

| Port | Direction | Requirement |
|---|---|---|
| TCP 443 | Office user networks -> reverse proxy | Required; HTTPS with an internal certificate |
| TCP 80 | Office user networks -> reverse proxy | Optional; redirect to HTTPS only |
| TCP 8000 | Local host only | FastAPI upstream; bind to `127.0.0.1`, not a user-facing interface |
| TCP 5432 | API host -> PostgreSQL host only | Required for remote PostgreSQL; local Compose binds to loopback |
| TCP 443 outbound | API/worker host -> Microsoft identity platform and Graph | Required for Entra signing keys, ingestion-app tokens, and Microsoft Graph; users' browsers must also reach the organization's Entra sign-in endpoints |
| SSH/management | Admin jump host -> VM | Restrict per datacenter policy |

Do not allow office clients to access port 8000 directly or enable public internet ingress. Entra authentication does not replace internal network restrictions; restrict the HTTPS virtual host to approved office/VPN subnets and UAT users.

### DNS and certificates

- Allocate an internal DNS name, for example `sysnet-mail-uat.<internal-domain>`.
- Use an organization-issued TLS certificate and renew it through the normal internal process.
- Configure the reverse proxy to terminate TLS and forward the original host and scheme headers.
- Restrict access to `/docs` and `/openapi.json` to the UAT network/admin group if the proxy supports path-based controls.

## 4. Application configuration

Create a protected environment file outside the source checkout, for example `/etc/sysnet-mail-monitor/app.env`. Do not commit environment files or credentials to source control.

Backend PostgreSQL and Entra settings for local development:

```dotenv
APP_ENV=development
POSTGRES_DB=sysnet_mail_monitor
POSTGRES_USER=sysnet_mail_monitor
POSTGRES_PASSWORD=REPLACE_WITH_LOCAL_PASSWORD
POSTGRES_PORT=5432
DATABASE_URL=postgresql+psycopg://sysnet_mail_monitor:REPLACE_WITH_LOCAL_PASSWORD@127.0.0.1:5432/sysnet_mail_monitor
DEFAULT_ACK_SLA_MINUTES=15
REPORT_TIMEZONE=Asia/Singapore
ENTRA_TENANT_ID=REPLACE_WITH_TENANT_UUID
ENTRA_API_AUDIENCE=REPLACE_WITH_API_APP_CLIENT_ID
ENTRA_API_SCOPE=access_as_user
```

Frontend build-time settings go in `frontend/.env` (copy from `frontend/.env.example`):

```dotenv
VITE_ENTRA_TENANT_ID=REPLACE_WITH_TENANT_UUID
VITE_ENTRA_CLIENT_ID=REPLACE_WITH_SPA_APP_CLIENT_ID
VITE_ENTRA_API_SCOPE=api://REPLACE_WITH_API_APP_CLIENT_ID/access_as_user
VITE_ENTRA_REDIRECT_URI=https://sysnet-mail-uat.example.internal
```

Notes:

- Create separate single-tenant app registrations for the API and SPA. Expose the delegated `access_as_user` scope from the API app; configure the SPA as a Single-page application with each exact local/UAT redirect URI and grant its delegated API permission.
- Use the database-backed mailbox grants to explicitly assign each Entra user/group to a mailbox and actions. Engineer grants support view/acknowledge; supervisor grants may include reopen; Admin grants require explicit mail-view scope; Management/TV grants return aggregate data only. Do not use a global app role as a substitute for mailbox grants.
- The grant migration is present, but no grant administration UI/API exists. Provision grants only through an approved controlled process; protected routes deny access when a mailbox/action grant is absent.
- Group-based access currently depends on group IDs present in the signed API access-token `groups` claim; group-overage resolution is not implemented. Validate token claims before provisioning group grants, or use direct-user grants.
- `ENTRA_API_AUDIENCE` is the API app's client ID for the v2 access token. `VITE_ENTRA_API_SCOPE` is the exposed full scope URI. Frontend `VITE_` values are public identifiers, not credentials.
- Do not create a client secret for the SPA. The API validates Entra-signed bearer tokens; no signing secret is stored by this application.
- `APP_ENV` must not be set to `production` until Graph integration, mailbox authorization, and operational controls are implemented.
- `DEFAULT_ACK_SLA_MINUTES` is not an approved policy. Obtain approval and configure the required per-source policy before UAT.
- Set `REPORT_TIMEZONE` to the approved reporting time zone. `Asia/Singapore` above is an example, not a policy decision.
- Replace the example password with a unique local-only value, keeping `POSTGRES_PASSWORD` and the password in `DATABASE_URL` in sync. URL-encode reserved characters in the connection URL.
- For shared UAT, supply a private PostgreSQL `DATABASE_URL` through the secret/environment manager; do not place a real password in this document or source control.
- The runtime account requires no local database-file permissions when PostgreSQL is used.
- Configure `GRAPH_TENANT_ID`, `GRAPH_CLIENT_ID`, and `GRAPH_CLIENT_SECRET` for the worker using approved secret storage, separate from the API environment. The worker needs its own protected environment file (for example `/etc/sysnet-mail-monitor/worker.env`) containing those values and its PostgreSQL `DATABASE_URL`. `GRAPH_POLL_INTERVAL_SECONDS` defaults to 60 and cannot be lower than 10.
- Use a separate ingestion app and Exchange Application RBAC to restrict access to only approved source mailboxes. The worker does not validate the tenant's Exchange RBAC policy; verify it administratively before enabling sync. Do not grant Graph access to the SPA or put the secret in any `VITE_` variable.
- Add one enabled `graph_sync_cursors` row per approved mailbox/folder, with its Graph folder ID/name and approved `initial_sync_from` timestamp. Keep the date range within the Graph 5,000-message initial-filter limit; decide and validate historical backlog policy before use.

## 5. Build and deployment procedure

The following is a reference deployment flow for Linux. Adapt user/group names, directories, service management, and artifact promotion to datacenter standards.

### 5.1 Build the frontend

On an approved build machine with Node.js installed:

```bash
cd frontend
npm ci
npm run lint
npm run build
```

Deploy the contents of `frontend/dist/` to the reverse proxy's static web root. Do not deploy `frontend/node_modules/` or run the Vite development server in UAT.

### 5.2 Install the backend

Provision the PostgreSQL database and a dedicated database role first. For local development, copy `backend/.env.example` to `backend/.env`, set a local password, then start PostgreSQL from the repository root:

```bash
docker compose --env-file backend/.env up -d postgres
```

For shared UAT, use the datacenter PostgreSQL service instead of local Compose. Copy the `backend/` source to the application VM, create a dedicated unprivileged service account, and install packages in a virtual environment:

```bash
cd /opt/sysnet-mail-monitor/backend
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m alembic upgrade head
```

For production-like UAT service management, provide `DATABASE_URL` from the protected environment file/secret manager before running the migration command. The migration creates the `mail_monitor` schema and required tables, including durable Graph folder cursors. Do not run `alembic downgrade` as a routine deployment or against data that must be retained.

Configure the API service manager (for example, systemd) with:

- Working directory: `/opt/sysnet-mail-monitor/backend`
- Environment file: `/etc/sysnet-mail-monitor/app.env`
- Service user: dedicated non-login account
- Database: private PostgreSQL service, reachable only from the API host
- Restart policy: restart on failure, with logs sent to the system journal
- API command:

```bash
/opt/sysnet-mail-monitor/backend/.venv/bin/uvicorn \
  app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Keep the API bound to loopback and place it behind the internal reverse proxy. Use the organization's approved process to install, start, stop, and monitor the service.

Configure a separate worker service with the same backend release and database, but a worker-only environment file containing the Graph credentials. Do not pass Graph credentials into the API process. Run one worker instance:

```bash
/opt/sysnet-mail-monitor/backend/.venv/bin/python -m app.graph_sync
```

The worker loads `backend/.env.worker` for local development; shared deployments should use the service manager's protected worker environment. Its PostgreSQL advisory lock prevents concurrent worker processes from advancing the same delta cursors.

### 5.3 Reverse proxy reference

This abbreviated Nginx example illustrates the required routing. Replace paths, server name, and certificate locations with approved datacenter values; have the infrastructure team review it before use.

```nginx
server {
    listen 443 ssl;
    server_name sysnet-mail-uat.example.internal;

    ssl_certificate     /etc/ssl/certs/internal-uat.crt;
    ssl_certificate_key /etc/ssl/private/internal-uat.key;

    root /opt/sysnet-mail-monitor/frontend/dist;
    index index.html;

    location /api/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location / {
        try_files $uri $uri/ /index.html;
    }
}
```

Configure HTTP-to-HTTPS redirection and source-network allowlisting according to internal standards. Vite's `/api` proxy applies only while using its development server; the reverse proxy must provide this routing in UAT.

## 6. Operations and validation

### Health checks

After startup, verify these from the VM and through the internal HTTPS hostname:

```bash
curl -fsS http://127.0.0.1:8000/api/v1/health/live
curl -fsS http://127.0.0.1:8000/api/v1/health/ready
curl -fsS https://sysnet-mail-uat.example.internal/api/v1/health/ready
```

Expected readiness response includes `"status":"ready"` and `"sourceMode":"unconfigured"` until enabled mailbox/folder cursors are provisioned; it reports `degraded` when configured sources have no healthy sync and `live` when at least one source is healthy. Verify dashboard access by signing in through the browser; API data endpoints require an Entra bearer token.

### UAT smoke-test checklist

- [ ] Internal DNS resolves to the intended reverse proxy.
- [ ] Browser access uses HTTPS and is limited to the approved internal network.
- [ ] Dashboard loads, and mailbox, pending, overdue, and history views return data.
- [ ] Confirm the initial database contains no synthetic mailbox or delivery data.
- [ ] Verify each approved Graph mailbox's connection, folder coverage, provider IDs, bounded initial-sync date, and source `receivedDateTime`; confirm the selected date range does not exceed Graph's 5,000-message filtered-delta limit.
- [ ] Verify a user/group grant and a denied cross-mailbox request. Engineers acknowledge only in granted scope; only a supervisor grant allows reopen.
- [ ] Confirm Outlook read, move, archive, or reply actions leave a delivery pending until an authorized portal user explicitly acknowledges it.
- [ ] Confirm acknowledgement audit records contain the signed-in user's immutable Entra object ID and display identity.
- [ ] Restart the API and confirm PostgreSQL-backed state remains present.
- [ ] Confirm no external mailboxes are accessed and no real message content is entered.
- [ ] Confirm API, reverse proxy, and system logs are visible to the support team.
- [ ] Confirm backup and restore procedure for the selected database.

### Monitoring and backup

- Monitor service availability, `/api/v1/health/ready`, CPU, memory, disk space, API error rates, and reverse-proxy logs.
- Send service stdout/stderr to the system journal or the organization's log platform and configure retention/rotation.
- Back up the database and application configuration according to UAT data-retention policy. Protect the environment file and database from general user access.
- Use the database team's PostgreSQL backup and restore process; validate restoration periodically.
- Define retention, backup frequency, and restore expectations with the UAT owner. The prototype does not implement automated retention or backup.

## 7. UAT and production gates

Before the application is ready for real-data UAT, complete and validate at least:

1. Configure and validate Entra app registrations, API token validation, user/group mailbox grants, and denied cross-mailbox access.
2. Configure and test the implemented Microsoft Graph app-only worker for each approved mailbox, including durable polling/reconciliation and worker-only credential management.
3. Configure and test Exchange Online Application RBAC for the exact approved mailbox scope; verify allowed and denied mailbox access.
4. Approved, versioned SLA policy per source mailbox and the escalation/notification workflow.
5. PostgreSQL migrations, retention, backup/restore, and UAT concurrency testing.
6. Privacy review confirming metadata-only data handling, export/audit controls, and security testing.

Production rollout is a later approval gate and additionally requires production availability, recovery, load, alerting, monitoring, and change-management plans.

This document is for planning a restricted internal UAT installation only; it does not change the application's production startup guard or make the current source ready for real mailbox traffic.
