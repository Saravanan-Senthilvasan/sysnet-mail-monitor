import base64
import binascii
from contextlib import asynccontextmanager
from datetime import datetime, time, timedelta, timezone
import json
import os
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import and_, case, func, or_, select, text
from sqlalchemy.orm import Session, joinedload

from .authorization import MailboxAccess, resolve_mailbox_access
from .auth import (
    audit_actor,
    get_auth_mode,
    get_entra_settings,
    get_local_auth_settings,
    get_current_user,
    issue_local_access_token,
)
from .database import get_db
from .models import AuditEvent, Delivery, GraphSyncCursor, Mailbox, utc_now
from .schemas import AcknowledgeRequest, LocalLoginRequest, ReopenRequest
from .workflow import WorkflowError, acknowledge_delivery, reopen_delivery


APP_ENV = os.getenv("APP_ENV", "development").lower()
try:
    REPORT_TIMEZONE = ZoneInfo(os.getenv("REPORT_TIMEZONE", "UTC"))
except ZoneInfoNotFoundError as error:
    raise RuntimeError("REPORT_TIMEZONE must be a valid IANA timezone.") from error


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if get_auth_mode() == "entra":
        get_entra_settings()
    else:
        get_local_auth_settings()
    if APP_ENV == "production":
        raise RuntimeError(
            "Production startup is disabled until Microsoft Graph ingestion, mailbox authorization, "
            "and operational controls are configured."
        )
    yield


app = FastAPI(
    title="SYSNET ONE Mail Monitor API",
    version="0.1.0",
    description="Mail-monitor API. Live mailbox and Entra integrations must be configured before use.",
    lifespan=lifespan,
)


@app.exception_handler(WorkflowError)
async def workflow_error_handler(_request: Request, error: WorkflowError):
    return JSONResponse(
        status_code=error.status_code,
        content={"error": {"code": error.code, "message": error.message}},
    )


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _mailbox_data(session: Session, mailbox: Mailbox, now: datetime) -> dict:
    deliveries = session.scalars(
        select(Delivery).where(Delivery.mailbox_id == mailbox.id)
    ).all()
    pending = [delivery for delivery in deliveries if delivery.status == "pending"]
    overdue = [delivery for delivery in pending if delivery.due_at.replace(tzinfo=timezone.utc) <= now]
    oldest = min((delivery.received_at for delivery in pending), default=None)
    sync_errors = session.scalars(
        select(GraphSyncCursor.last_error).where(
            GraphSyncCursor.mailbox_id == mailbox.id,
            GraphSyncCursor.enabled.is_(True),
            GraphSyncCursor.last_error.is_not(None),
        )
    ).all()
    return {
        "id": mailbox.id,
        "name": mailbox.name,
        "email": mailbox.email,
        "category": mailbox.category,
        "provider": mailbox.provider,
        "enabled": mailbox.enabled,
        "healthStatus": mailbox.health_status,
        "lastSuccessfulSyncAt": _iso(mailbox.last_successful_sync_at),
        "syncError": sync_errors[0] if sync_errors else None,
        "ackSlaSeconds": mailbox.ack_sla_seconds,
        "pendingCount": len(pending),
        "overdueCount": len(overdue),
        "oldestPendingAt": _iso(oldest),
        "receivedToday": sum(
            1 for delivery in deliveries
            if delivery.received_at.replace(tzinfo=timezone.utc).astimezone(REPORT_TIMEZONE).date()
            == now.astimezone(REPORT_TIMEZONE).date()
        ),
    }


def _delivery_data(delivery: Delivery, mailbox: Mailbox, now: datetime) -> dict:
    received_at = delivery.received_at.replace(tzinfo=timezone.utc) if delivery.received_at.tzinfo is None else delivery.received_at
    due_at = delivery.due_at.replace(tzinfo=timezone.utc) if delivery.due_at.tzinfo is None else delivery.due_at
    return {
        "id": delivery.id,
        "mailboxId": delivery.mailbox_id,
        "mailboxName": mailbox.name,
        "mailboxEmail": mailbox.email,
        "mailboxCategory": mailbox.category,
        "subject": delivery.subject,
        "senderName": delivery.sender_name,
        "senderAddress": delivery.sender_address,
        "receivedAt": _iso(received_at),
        "capturedAt": _iso(delivery.captured_at),
        "dueAt": _iso(due_at),
        "isRead": delivery.is_read,
        "outlookUrl": delivery.outlook_url,
        "status": delivery.status,
        "isOverdue": delivery.status == "pending" and due_at <= now,
        "acknowledgedAt": _iso(delivery.acknowledged_at),
        "acknowledgedBy": delivery.acknowledged_by,
        "version": delivery.version,
        "reopenCycle": delivery.reopen_cycle,
    }


def _cursor_encode(payload: dict) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _cursor_decode(value: str) -> dict:
    try:
        padded = value + "=" * (-len(value) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode()))
        if not isinstance(payload, dict) or not {"snapshotAt", "receivedAt", "id", "group"} <= payload.keys():
            raise ValueError("cursor fields are missing")
        snapshot_at = datetime.fromisoformat(payload["snapshotAt"].replace("Z", "+00:00"))
        received_at = datetime.fromisoformat(payload["receivedAt"].replace("Z", "+00:00"))
        if payload["group"] not in (0, 1, None) or not isinstance(payload["id"], str):
            raise ValueError("cursor fields are invalid")
        return {**payload, "snapshotAt": snapshot_at, "receivedAt": received_at}
    except (ValueError, KeyError, TypeError, json.JSONDecodeError, binascii.Error) as error:
        raise WorkflowError(422, "invalid_cursor", "The pagination cursor is invalid.") from error


def _require_mailbox_scope(scope: MailboxAccess) -> set[str]:
    if not scope.view_ids:
        raise WorkflowError(403, "mailbox_scope_required", "No mailbox view grants are assigned to this account.")
    return scope.view_ids


def _source_mode(session: Session, mailbox_ids: set[str], connected_count: int) -> str:
    if not mailbox_ids:
        return "unconfigured"
    configured_count = session.scalar(
        select(func.count()).select_from(GraphSyncCursor).join(
            Mailbox, GraphSyncCursor.mailbox_id == Mailbox.id
        ).where(
            GraphSyncCursor.mailbox_id.in_(mailbox_ids),
            GraphSyncCursor.enabled.is_(True),
            Mailbox.enabled.is_(True),
        )
    )
    if not configured_count:
        return "unconfigured"
    return "live" if connected_count else "degraded"


def _require_delivery_grant(
    session: Session,
    delivery_id: str,
    mailbox_ids: set[str],
    permission_ids: set[str],
) -> Delivery:
    delivery = session.get(Delivery, delivery_id)
    if delivery is None or delivery.mailbox_id not in mailbox_ids or delivery.mailbox_id not in permission_ids:
        raise WorkflowError(404, "delivery_not_found", "Delivery not found.")
    return delivery


@app.get("/api/v1/health/live")
def live_health():
    return {"status": "live"}


@app.get("/api/v1/health/ready")
def ready_health(session: Annotated[Session, Depends(get_db)]):
    session.execute(text("SELECT 1"))
    configured = session.scalar(
        select(func.count()).select_from(GraphSyncCursor).join(
            Mailbox, GraphSyncCursor.mailbox_id == Mailbox.id
        ).where(
            GraphSyncCursor.enabled.is_(True),
            Mailbox.enabled.is_(True),
        )
    )
    healthy = session.scalar(
        select(func.count()).select_from(Mailbox).where(
            Mailbox.enabled.is_(True),
            Mailbox.health_status == "healthy",
        )
    )
    source_mode = "live" if healthy else "degraded" if configured else "unconfigured"
    return {"status": "ready", "sourceMode": source_mode}


@app.post("/api/v1/auth/local/login")
def local_login(body: LocalLoginRequest):
    if get_auth_mode() != "local":
        raise WorkflowError(404, "local_auth_unavailable", "Local sign-in is not enabled.")
    return issue_local_access_token(body.username, body.password)


@app.get("/api/v1/dashboard")
def dashboard(
    session: Annotated[Session, Depends(get_db)],
    user: Annotated[dict, Depends(get_current_user)],
):
    scope = resolve_mailbox_access(session, user)
    scoped_mailbox_ids = scope.view_ids | scope.aggregate_mailbox_ids
    if not scoped_mailbox_ids and not scope.can_configure:
        raise WorkflowError(403, "mailbox_scope_required", "No mailbox grants are assigned to this account.")
    now = utc_now()
    visible_mailboxes = scope.view_ids
    mailboxes = session.scalars(
        select(Mailbox).where(Mailbox.id.in_(visible_mailboxes)).order_by(Mailbox.name)
    ).all() if visible_mailboxes else []
    mailbox_data = [_mailbox_data(session, mailbox, now) for mailbox in mailboxes]
    all_deliveries = session.scalars(
        select(Delivery).where(Delivery.mailbox_id.in_(scoped_mailbox_ids))
    ).all()
    pending = [delivery for delivery in all_deliveries if delivery.status == "pending"]
    overdue = [
        delivery for delivery in pending
        if delivery.due_at.replace(tzinfo=timezone.utc) <= now
    ]
    day_start = datetime.combine(now.astimezone(REPORT_TIMEZONE).date(), time.min, REPORT_TIMEZONE)
    day_end = day_start + timedelta(days=1)
    received_today = sum(
        1 for delivery in all_deliveries
        if day_start <= delivery.received_at.replace(tzinfo=timezone.utc).astimezone(REPORT_TIMEZONE) < day_end
    )
    connected_count = session.scalar(
        select(func.count()).select_from(Mailbox).where(
            Mailbox.id.in_(scoped_mailbox_ids),
            Mailbox.health_status == "healthy",
        )
    ) if scoped_mailbox_ids else 0
    pending_mailbox_ids = {delivery.mailbox_id for delivery in pending}
    return {
        "serverTime": _iso(now),
        "reportTimezone": str(REPORT_TIMEZONE),
        "sourceMode": _source_mode(session, scoped_mailbox_ids, connected_count),
        "totalMailboxes": len(scoped_mailbox_ids),
        "connectedMailboxes": connected_count,
        "identityConfigured": get_entra_settings() is not None,
        "permissions": {
            "mailboxes": {
                mailbox_id: permissions
                for mailbox_id, permissions in scope.permissions.items()
                if mailbox_id in visible_mailboxes
            },
            "canConfigure": scope.can_configure,
            "canViewAggregate": scope.can_view_aggregate,
            "canViewMail": bool(visible_mailboxes),
            "canViewHistory": scope.can_view_history,
            "aggregateOnly": not bool(visible_mailboxes) and scope.can_view_aggregate,
        },
        "receivedToday": received_today,
        "pendingCount": len(pending),
        "overdueCount": len(overdue),
        "mailboxesPendingCount": len(pending_mailbox_ids),
        "mailboxes": mailbox_data,
    }


@app.get("/api/v1/mailboxes")
def list_mailboxes(
    session: Annotated[Session, Depends(get_db)],
    user: Annotated[dict, Depends(get_current_user)],
):
    mailbox_ids = _require_mailbox_scope(resolve_mailbox_access(session, user))
    now = utc_now()
    mailboxes = session.scalars(
        select(Mailbox).where(Mailbox.id.in_(mailbox_ids)).order_by(Mailbox.name)
    ).all()
    return {"items": [_mailbox_data(session, mailbox, now) for mailbox in mailboxes], "serverTime": _iso(now)}


@app.get("/api/v1/mailboxes/{mailbox_id}")
def get_mailbox(
    mailbox_id: str,
    session: Annotated[Session, Depends(get_db)],
    user: Annotated[dict, Depends(get_current_user)],
):
    if mailbox_id not in _require_mailbox_scope(resolve_mailbox_access(session, user)):
        raise WorkflowError(404, "mailbox_not_found", "Mailbox not found.")
    mailbox = session.get(Mailbox, mailbox_id)
    if mailbox is None:
        raise WorkflowError(404, "mailbox_not_found", "Mailbox not found.")
    return _mailbox_data(session, mailbox, utc_now())


@app.get("/api/v1/deliveries")
def list_deliveries(
    session: Annotated[Session, Depends(get_db)],
    user: Annotated[dict, Depends(get_current_user)],
    mailbox_id: str | None = Query(default=None, alias="mailboxId"),
    status: str = Query(default="pending"),
    search: str | None = None,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
):
    mailbox_ids = _require_mailbox_scope(resolve_mailbox_access(session, user))
    if mailbox_id and mailbox_id not in mailbox_ids:
        raise WorkflowError(404, "mailbox_not_found", "Mailbox not found.")
    if status not in {"pending", "acknowledged", "all"}:
        raise WorkflowError(422, "invalid_status", "Status must be pending, acknowledged, or all.")
    now = utc_now()
    snapshot_at = now
    after = None
    if cursor:
        after = _cursor_decode(cursor)
        snapshot_at = after["snapshotAt"]

    query = select(Delivery).options(joinedload(Delivery.mailbox))
    query = query.where(Delivery.mailbox_id.in_(mailbox_ids))
    if mailbox_id:
        query = query.where(Delivery.mailbox_id == mailbox_id)
    if status != "all":
        query = query.where(Delivery.status == status)
    if search:
        term = f"%{search.strip()}%"
        query = query.join(Mailbox).where(or_(
            Delivery.subject.ilike(term),
            Delivery.sender_name.ilike(term),
            Delivery.sender_address.ilike(term),
            Mailbox.name.ilike(term),
            Mailbox.email.ilike(term),
        ))

    overdue_group = case((Delivery.due_at <= snapshot_at, 0), else_=1)
    if status == "pending":
        query = query.order_by(overdue_group.asc(), Delivery.received_at.asc(), Delivery.id.asc())
        if after:
            group = int(after["group"])
            received_at = after["receivedAt"]
            query = query.where(or_(
                overdue_group > group,
                and_(
                    overdue_group == group,
                    or_(
                        Delivery.received_at > received_at,
                        and_(Delivery.received_at == received_at, Delivery.id > after["id"]),
                    ),
                ),
            ))
    else:
        query = query.order_by(Delivery.received_at.desc(), Delivery.id.desc())
        if after:
            received_at = after["receivedAt"]
            query = query.where(or_(
                Delivery.received_at < received_at,
                and_(Delivery.received_at == received_at, Delivery.id < after["id"]),
            ))

    selected = session.scalars(query.limit(limit + 1)).unique().all()
    has_more = len(selected) > limit
    page = selected[:limit]
    next_cursor = None
    if has_more and page:
        last = page[-1]
        last_is_overdue = last.due_at.replace(tzinfo=timezone.utc) <= snapshot_at
        next_cursor = _cursor_encode({
            "snapshotAt": _iso(snapshot_at),
            "group": 0 if last_is_overdue else 1,
            "receivedAt": _iso(last.received_at),
            "id": last.id,
        })
    return {
        "items": [_delivery_data(delivery, delivery.mailbox, now) for delivery in page],
        "nextCursor": next_cursor,
        "serverTime": _iso(now),
    }


@app.post("/api/v1/deliveries/{delivery_id}/ack")
def acknowledge(
    delivery_id: str,
    body: AcknowledgeRequest,
    session: Annotated[Session, Depends(get_db)],
    user: Annotated[dict, Depends(get_current_user)],
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=128),
):
    scope = resolve_mailbox_access(session, user)
    delivery = _require_delivery_grant(
        session,
        delivery_id,
        scope.view_ids,
        scope.acknowledge_ids,
    )
    delivery = acknowledge_delivery(
        session,
        delivery.id,
        body.expectedVersion,
        audit_actor(user),
        idempotency_key=idempotency_key,
        actor_id=user["oid"],
    )
    mailbox = session.get(Mailbox, delivery.mailbox_id)
    return _delivery_data(delivery, mailbox, utc_now())


@app.post("/api/v1/deliveries/{delivery_id}/reopen")
def reopen(
    delivery_id: str,
    body: ReopenRequest,
    session: Annotated[Session, Depends(get_db)],
    user: Annotated[dict, Depends(get_current_user)],
):
    scope = resolve_mailbox_access(session, user)
    delivery = _require_delivery_grant(
        session,
        delivery_id,
        scope.view_ids,
        scope.reopen_ids,
    )
    delivery = reopen_delivery(
        session,
        delivery.id,
        body.expectedVersion,
        audit_actor(user),
        body.reason,
        actor_id=user["oid"],
    )
    mailbox = session.get(Mailbox, delivery.mailbox_id)
    return _delivery_data(delivery, mailbox, utc_now())


@app.get("/api/v1/history")
def history(
    session: Annotated[Session, Depends(get_db)],
    user: Annotated[dict, Depends(get_current_user)],
    search: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
):
    scope = resolve_mailbox_access(session, user)
    if not scope.history_all_ids and not scope.history_own_ids:
        raise WorkflowError(403, "mailbox_scope_required", "No history grants are assigned to this account.")
    query = (
        select(AuditEvent)
        .options(joinedload(AuditEvent.delivery).joinedload(Delivery.mailbox))
        .join(AuditEvent.delivery)
        .where(or_(
            Delivery.mailbox_id.in_(scope.history_all_ids) if scope.history_all_ids else False,
            and_(
                Delivery.mailbox_id.in_(scope.history_own_ids),
                AuditEvent.actor_id == user["oid"],
            ) if scope.history_own_ids else False,
        ))
        .order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc())
    )
    if search:
        term = f"%{search.strip()}%"
        query = query.join(Delivery.mailbox).where(or_(
            Delivery.subject.ilike(term),
            AuditEvent.actor.ilike(term),
            AuditEvent.reason.ilike(term),
            Mailbox.name.ilike(term),
        ))
    events = session.scalars(query.limit(limit)).unique().all()
    return {
        "items": [{
            "id": event.id,
            "deliveryId": event.delivery_id,
            "mailboxId": event.delivery.mailbox_id,
            "mailboxName": event.delivery.mailbox.name,
            "subject": event.delivery.subject,
            "actor": event.actor,
            "eventType": event.event_type,
            "oldState": event.old_state,
            "newState": event.new_state,
            "occurredAt": _iso(event.occurred_at),
            "reason": event.reason,
            "breached": bool(event.event_data.get("breached", False)),
            "version": event.event_data.get("version"),
        } for event in events],
        "serverTime": _iso(utc_now()),
    }


