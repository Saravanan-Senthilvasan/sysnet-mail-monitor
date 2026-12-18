from datetime import datetime, timedelta, timezone
import json
import logging
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

load_dotenv(Path(__file__).resolve().parents[1] / ".env.worker")

from .database import SessionLocal, engine
from .models import Delivery, GraphSyncCursor, Mailbox, utc_now
from .workflow import record_deliveries_received


GRAPH_ROOT = "https://graph.microsoft.com/v1.0"
GRAPH_SELECT = "id,subject,from,receivedDateTime,isRead,webLink"
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}
LOGGER = logging.getLogger("mail_monitor.graph_sync")


class GraphSyncError(RuntimeError):
    pass


class GraphSettings:
    def __init__(self, tenant_id: str, client_id: str, client_secret: str, interval_seconds: int):
        self.tenant_id = tenant_id
        self.client_id = client_id
        self.client_secret = client_secret
        self.interval_seconds = interval_seconds

    @classmethod
    def from_env(cls):
        tenant_id = os.getenv("GRAPH_TENANT_ID", "").strip()
        client_id = os.getenv("GRAPH_CLIENT_ID", "").strip()
        client_secret = os.getenv("GRAPH_CLIENT_SECRET", "")
        configured = (tenant_id, client_id, client_secret)
        if not any(configured):
            raise RuntimeError("Graph sync requires GRAPH_TENANT_ID, GRAPH_CLIENT_ID, and GRAPH_CLIENT_SECRET.")
        if not all(configured):
            raise RuntimeError("GRAPH_TENANT_ID, GRAPH_CLIENT_ID, and GRAPH_CLIENT_SECRET must all be configured.")
        try:
            interval_seconds = int(os.getenv("GRAPH_POLL_INTERVAL_SECONDS", "60"))
        except ValueError as error:
            raise RuntimeError("GRAPH_POLL_INTERVAL_SECONDS must be an integer.") from error
        if interval_seconds < 10:
            raise RuntimeError("GRAPH_POLL_INTERVAL_SECONDS must be at least 10.")
        return cls(tenant_id, client_id, client_secret, interval_seconds)


class GraphClient:
    def __init__(self, settings: GraphSettings):
        self.settings = settings
        self._token = None
        self._token_expiry = 0.0

    def _read_json(self, request: Request, retry: bool) -> dict:
        attempts = 4 if retry else 1
        for attempt in range(attempts):
            try:
                with urlopen(request, timeout=20) as response:
                    payload = json.loads(response.read())
                if not isinstance(payload, dict):
                    raise GraphSyncError("Microsoft Graph returned an invalid response.")
                return payload
            except HTTPError as error:
                if retry and error.code in RETRYABLE_STATUSES and attempt + 1 < attempts:
                    retry_after = error.headers.get("Retry-After", "")
                    delay = int(retry_after) if retry_after.isdigit() else 2 ** attempt
                    time.sleep(min(delay, 30))
                    continue
                raise GraphSyncError(f"Microsoft Graph request failed with HTTP {error.code}.") from error
            except (URLError, TimeoutError, OSError) as error:
                if retry and attempt + 1 < attempts:
                    time.sleep(2 ** attempt)
                    continue
                raise GraphSyncError("Microsoft Graph could not be reached.") from error
            except (json.JSONDecodeError, UnicodeDecodeError) as error:
                raise GraphSyncError("Microsoft Graph returned invalid JSON.") from error
        raise GraphSyncError("Microsoft Graph request failed after retries.")

    def _get_token(self) -> str:
        if self._token and time.monotonic() < self._token_expiry:
            return self._token
        token_url = (
            f"https://login.microsoftonline.com/{quote(self.settings.tenant_id, safe='')}"
            "/oauth2/v2.0/token"
        )
        body = urlencode({
            "client_id": self.settings.client_id,
            "client_secret": self.settings.client_secret,
            "scope": "https://graph.microsoft.com/.default",
            "grant_type": "client_credentials",
        }).encode()
        request = Request(token_url, data=body, headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        })
        payload = self._read_json(request, retry=False)
        token = payload.get("access_token")
        expires_in = payload.get("expires_in")
        if not isinstance(token, str) or not token or not isinstance(expires_in, (int, float)):
            raise GraphSyncError("Microsoft identity platform returned an invalid access token response.")
        self._token = token
        self._token_expiry = time.monotonic() + max(0, expires_in - 60)
        return token

    @staticmethod
    def _validate_graph_url(url: str) -> None:
        try:
            parsed = urlsplit(url)
            port = parsed.port
        except ValueError as error:
            raise GraphSyncError("Microsoft Graph returned an invalid continuation URL.") from error
        if (
            parsed.scheme != "https"
            or parsed.hostname != "graph.microsoft.com"
            or port not in (None, 443)
            or not parsed.path.startswith("/v1.0/")
        ):
            raise GraphSyncError("Microsoft Graph returned an unexpected continuation URL.")

    def delta_pages(
        self,
        mailbox_email: str,
        folder_id: str,
        delta_link: str | None,
        initial_sync_from: datetime,
    ):
        if delta_link:
            url = delta_link
        else:
            if initial_sync_from.tzinfo is None:
                raise GraphSyncError("The initial sync timestamp must include a timezone.")
            mailbox = quote(mailbox_email, safe="")
            folder = quote(folder_id, safe="")
            query = urlencode({
                "$select": GRAPH_SELECT,
                "$filter": f"receivedDateTime ge {initial_sync_from.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')}",
            })
            url = f"{GRAPH_ROOT}/users/{mailbox}/mailFolders/{folder}/messages/delta?{query}"

        while True:
            self._validate_graph_url(url)
            request = Request(url, headers={
                "Authorization": f"Bearer {self._get_token()}",
                "Accept": "application/json",
                "Prefer": 'IdType="ImmutableId", odata.maxpagesize=100',
            })
            payload = self._read_json(request, retry=True)
            messages = payload.get("value")
            if not isinstance(messages, list) or not all(isinstance(item, dict) for item in messages):
                raise GraphSyncError("Microsoft Graph returned an invalid delta page.")
            next_link = payload.get("@odata.nextLink")
            next_delta_link = payload.get("@odata.deltaLink")
            if next_link is not None and not isinstance(next_link, str):
                raise GraphSyncError("Microsoft Graph returned an invalid nextLink.")
            if next_delta_link is not None and not isinstance(next_delta_link, str):
                raise GraphSyncError("Microsoft Graph returned an invalid deltaLink.")
            yield messages, next_link, next_delta_link
            if next_link:
                url = next_link
                continue
            if not next_delta_link:
                raise GraphSyncError("Microsoft Graph delta response did not include a continuation link.")
            return


def _parse_received_at(value) -> datetime:
    if not isinstance(value, str):
        raise GraphSyncError("A Graph message has no valid receivedDateTime.")
    try:
        received_at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise GraphSyncError("A Graph message has an invalid receivedDateTime.") from error
    if received_at.tzinfo is None:
        raise GraphSyncError("A Graph message receivedDateTime must include a timezone.")
    return received_at.astimezone(timezone.utc)


def _message_metadata(message: dict) -> dict:
    provider_id = message.get("id")
    if not isinstance(provider_id, str) or not provider_id or len(provider_id) > 512:
        raise GraphSyncError("A Graph message has an invalid provider message ID.")
    subject = message.get("subject", "")
    if not isinstance(subject, str) or len(subject) > 998:
        raise GraphSyncError("A Graph message has an invalid subject.")
    sender = message.get("from") or {}
    email_address = sender.get("emailAddress") or {} if isinstance(sender, dict) else {}
    sender_name = email_address.get("name", "")
    sender_address = email_address.get("address", "")
    if not isinstance(sender_name, str) or len(sender_name) > 200:
        raise GraphSyncError("A Graph message has an invalid sender name.")
    if not isinstance(sender_address, str) or len(sender_address) > 254:
        raise GraphSyncError("A Graph message has an invalid sender address.")
    outlook_url = message.get("webLink")
    if outlook_url is not None and (not isinstance(outlook_url, str) or len(outlook_url) > 2048):
        raise GraphSyncError("A Graph message has an invalid Outlook link.")
    is_read = message.get("isRead", False)
    if not isinstance(is_read, bool):
        raise GraphSyncError("A Graph message has an invalid read state.")
    return {
        "provider_message_id": provider_id,
        "subject": subject,
        "sender_name": sender_name,
        "sender_address": sender_address,
        "received_at": _parse_received_at(message.get("receivedDateTime")),
        "is_read": is_read,
        "outlook_url": outlook_url,
    }


def sync_folder(
    session: Session,
    graph_client: GraphClient,
    cursor: GraphSyncCursor,
    now: datetime | None = None,
) -> int:
    mailbox = cursor.mailbox
    synced_at = now or utc_now()
    inserted_count = 0

    for messages, next_link, delta_link in graph_client.delta_pages(
        mailbox.email, cursor.folder_id, cursor.delta_link, cursor.initial_sync_from
    ):
        received_deliveries = []
        added_by_provider_id = {}
        for message in messages:
            if "@removed" in message:
                continue
            metadata = _message_metadata(message)
            provider_id = metadata["provider_message_id"]
            if provider_id in added_by_provider_id:
                delivery = added_by_provider_id[provider_id]
                delivery.subject = metadata["subject"]
                delivery.sender_name = metadata["sender_name"]
                delivery.sender_address = metadata["sender_address"]
                delivery.is_read = metadata["is_read"]
                delivery.outlook_url = metadata["outlook_url"]
                continue
            existing = session.scalar(select(Delivery).where(
                Delivery.mailbox_id == mailbox.id,
                Delivery.provider_message_id == provider_id,
            ))
            if existing:
                existing.is_read = metadata["is_read"]
                existing.subject = metadata["subject"]
                existing.sender_name = metadata["sender_name"]
                existing.sender_address = metadata["sender_address"]
                existing.outlook_url = metadata["outlook_url"]
                continue

            received_at = metadata.pop("received_at")
            delivery = Delivery(
                id=str(uuid4()),
                mailbox_id=mailbox.id,
                received_at=received_at,
                captured_at=synced_at,
                due_at=received_at + timedelta(seconds=mailbox.ack_sla_seconds),
                status="pending",
                version=1,
                reopen_cycle=0,
                **metadata,
            )
            session.add(delivery)
            received_deliveries.append(delivery)
            added_by_provider_id[provider_id] = delivery

        if received_deliveries:
            record_deliveries_received(session, received_deliveries, "microsoft_graph_sync")
            inserted_count += len(received_deliveries)
        else:
            session.commit()

        if next_link:
            continue
        if not delta_link:
            raise GraphSyncError("Microsoft Graph delta response did not include a deltaLink.")
        cursor.delta_link = delta_link
        cursor.last_successful_sync_at = synced_at
        cursor.last_error = None
        mailbox.last_successful_sync_at = synced_at
        mailbox.health_status = "healthy"
        session.commit()

    return inserted_count


def _record_sync_error(session: Session, cursor_id: str, error: GraphSyncError) -> None:
    cursor = session.scalar(
        select(GraphSyncCursor).options(joinedload(GraphSyncCursor.mailbox)).where(
            GraphSyncCursor.id == cursor_id
        )
    )
    if cursor is None:
        raise RuntimeError(f"Graph sync cursor {cursor_id} disappeared during sync.")
    cursor.last_error = str(error)[:1000]
    cursor.mailbox.health_status = "error"
    session.commit()


def run_sync_cycle(graph_client: GraphClient) -> None:
    with SessionLocal() as session:
        cursors = session.scalars(
            select(GraphSyncCursor)
            .options(joinedload(GraphSyncCursor.mailbox))
            .join(GraphSyncCursor.mailbox)
            .where(GraphSyncCursor.enabled.is_(True), Mailbox.enabled.is_(True))
            .order_by(GraphSyncCursor.mailbox_id, GraphSyncCursor.folder_id)
        ).all()
        for cursor in cursors:
            cursor_id = cursor.id
            try:
                count = sync_folder(session, graph_client, cursor)
                LOGGER.info(
                    "Synced %s messages for mailbox %s folder %s",
                    count,
                    cursor.mailbox.email,
                    cursor.folder_name,
                )
            except GraphSyncError as error:
                session.rollback()
                _record_sync_error(session, cursor_id, error)
                LOGGER.error(
                    "Graph sync failed for mailbox %s folder %s: %s",
                    cursor.mailbox.email,
                    cursor.folder_name,
                    error,
                )


def run_worker() -> None:
    settings = GraphSettings.from_env()
    graph_client = GraphClient(settings)
    if engine.dialect.name != "postgresql":
        raise RuntimeError("The Microsoft Graph worker requires PostgreSQL.")
    lock_connection = engine.connect()
    lock_key = 7310923481027
    acquired = lock_connection.exec_driver_sql(
        "SELECT pg_try_advisory_lock(%s)", (lock_key,)
    ).scalar()
    if not acquired:
        lock_connection.close()
        raise RuntimeError("Another Microsoft Graph sync worker is already running.")
    LOGGER.info("Microsoft Graph sync worker started.")
    try:
        while True:
            run_sync_cycle(graph_client)
            time.sleep(settings.interval_seconds)
    finally:
        lock_connection.exec_driver_sql("SELECT pg_advisory_unlock(%s)", (lock_key,))
        lock_connection.close()


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    run_worker()
