import os
import unittest
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

os.environ.setdefault("DATABASE_URL", "sqlite://")

from backend.app.database import Base
from backend.app.graph_sync import GraphClient, GraphSettings, GraphSyncError, sync_folder
from backend.app.models import AuditEvent, Delivery, GraphSyncCursor, Mailbox, OutboxEvent


class FakeGraphClient:
    def __init__(self, pages):
        self.pages = pages
        self.requested = []

    def delta_pages(self, mailbox_email, folder_id, delta_link, initial_sync_from):
        self.requested.append((mailbox_email, folder_id, delta_link, initial_sync_from))
        yield from self.pages


class GraphSyncTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        ).execution_options(schema_translate_map={"mail_monitor": None})
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine, expire_on_commit=False)
        self.mailbox = Mailbox(
            id="mb-1",
            name="Helpdesk",
            email="helpdesk@example.com",
            category="Helpdesk",
            ack_sla_seconds=900,
        )
        self.cursor = GraphSyncCursor(
            id="cursor-1",
            mailbox=self.mailbox,
            folder_id="inbox",
            folder_name="Inbox",
            initial_sync_from=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        self.session.add(self.cursor)
        self.session.commit()
        self.received_at = datetime(2026, 12, 17, 8, 0, tzinfo=timezone.utc)
        self.now = self.received_at + timedelta(minutes=5)

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    def message(self, **overrides):
        message = {
            "id": "graph-message-1",
            "subject": "VPN access",
            "from": {"emailAddress": {"name": "Alex", "address": "alex@example.com"}},
            "receivedDateTime": self.received_at.isoformat(),
            "isRead": False,
            "webLink": "https://outlook.office.com/mail/deeplink/graph-message-1",
        }
        return {**message, **overrides}

    def test_ingests_metadata_and_keeps_read_state_separate_from_acknowledgement(self):
        client = FakeGraphClient([(
            [self.message()],
            None,
            "https://graph.microsoft.com/v1.0/delta?token=first",
        )])

        inserted = sync_folder(self.session, client, self.cursor, now=self.now)

        delivery = self.session.scalar(select(Delivery))
        self.assertEqual(inserted, 1)
        self.assertEqual(delivery.status, "pending")
        self.assertFalse(delivery.is_read)
        self.assertEqual(delivery.received_at, self.received_at)
        self.assertEqual(delivery.due_at, self.received_at + timedelta(minutes=15))
        self.assertEqual(self.cursor.delta_link, "https://graph.microsoft.com/v1.0/delta?token=first")
        self.assertEqual(self.mailbox.health_status, "healthy")
        self.assertEqual(self.session.scalar(select(func.count()).select_from(AuditEvent)), 1)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(OutboxEvent)), 1)

    def test_delta_replay_updates_metadata_without_duplicate_delivery_or_acknowledgement(self):
        initial = FakeGraphClient([(
            [self.message()],
            None,
            "https://graph.microsoft.com/v1.0/delta?token=first",
        )])
        sync_folder(self.session, initial, self.cursor, now=self.now)
        changed = FakeGraphClient([(
            [
                self.message(isRead=True, subject="VPN access updated"),
                {"id": "graph-message-removed", "@removed": {"reason": "deleted"}},
            ],
            None,
            "https://graph.microsoft.com/v1.0/delta?token=second",
        )])

        inserted = sync_folder(self.session, changed, self.cursor, now=self.now)

        delivery = self.session.scalar(select(Delivery))
        self.assertEqual(inserted, 0)
        self.assertTrue(delivery.is_read)
        self.assertEqual(delivery.subject, "VPN access updated")
        self.assertEqual(delivery.status, "pending")
        self.assertEqual(self.session.scalar(select(func.count()).select_from(Delivery)), 1)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(AuditEvent)), 1)
        self.assertEqual(changed.requested, [(
            "helpdesk@example.com",
            "inbox",
            "https://graph.microsoft.com/v1.0/delta?token=first",
            datetime(2026, 12, 1, tzinfo=timezone.utc),
        )])

    def test_duplicate_provider_ids_in_a_delta_page_create_one_delivery(self):
        client = FakeGraphClient([(
            [self.message(), self.message(isRead=True)],
            None,
            "https://graph.microsoft.com/v1.0/delta?token=first",
        )])

        inserted = sync_folder(self.session, client, self.cursor, now=self.now)

        delivery = self.session.scalar(select(Delivery))
        self.assertEqual(inserted, 1)
        self.assertTrue(delivery.is_read)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(Delivery)), 1)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(AuditEvent)), 1)

    def test_graph_continuation_urls_must_remain_on_the_graph_v1_endpoint(self):
        with self.assertRaises(GraphSyncError):
            GraphClient._validate_graph_url("https://attacker.example/v1.0/messages")
        with self.assertRaises(GraphSyncError):
            GraphClient._validate_graph_url("https://graph.microsoft.com.evil.example/v1.0/messages")
        GraphClient._validate_graph_url("https://graph.microsoft.com/v1.0/messages?$skiptoken=opaque")

    def test_initial_delta_selects_only_approved_metadata(self):
        client = GraphClient(GraphSettings("tenant", "client", "secret", 60))
        client._get_token = lambda: "token"
        request_urls = []
        requests = []

        def fake_read_json(request, retry):
            request_urls.append(request.full_url)
            requests.append(request)
            return {
                "value": [],
                "@odata.deltaLink": "https://graph.microsoft.com/v1.0/delta?token=first",
            }

        client._read_json = fake_read_json
        list(client.delta_pages(
            "helpdesk@example.com",
            "inbox",
            None,
            datetime(2026, 12, 1, tzinfo=timezone.utc),
        ))

        query = parse_qs(urlsplit(request_urls[0]).query)
        self.assertEqual(query["$select"], ["id,subject,from,receivedDateTime,isRead,webLink"])
        self.assertEqual(query["$filter"], ["receivedDateTime ge 2026-12-01T00:00:00Z"])
        self.assertNotIn("body", query["$select"][0])
        self.assertEqual(requests[0].get_header("Prefer"), 'IdType="ImmutableId", odata.maxpagesize=100')
        self.assertEqual(requests[0].get_header("Authorization"), "Bearer token")


if __name__ == "__main__":
    unittest.main()
