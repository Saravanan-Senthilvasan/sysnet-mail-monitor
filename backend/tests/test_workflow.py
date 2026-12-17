import unittest
from datetime import datetime, timedelta, timezone
import os

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

os.environ.setdefault("DATABASE_URL", "sqlite://")

from backend.app.database import Base
from backend.app.models import AuditEvent, Delivery, Mailbox, OutboxEvent
from backend.app.workflow import WorkflowError, acknowledge_delivery, reopen_delivery


class DeliveryWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        ).execution_options(schema_translate_map={"mail_monitor": None})
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine, expire_on_commit=False)
        now = datetime.now(timezone.utc)
        self.session.add(Mailbox(
            id="mb-1",
            name="Helpdesk Singapore",
            email="helpdesk@example.com",
            category="Helpdesk",
            ack_sla_seconds=900,
        ))
        self.session.add(Delivery(
            id="delivery-1",
            mailbox_id="mb-1",
            subject="VPN request",
            sender_name="Alex",
            sender_address="alex@example.com",
            received_at=now - timedelta(minutes=20),
            captured_at=now - timedelta(minutes=20),
            due_at=now - timedelta(minutes=5),
            status="pending",
            version=3,
        ))
        self.session.add(Delivery(
            id="delivery-2",
            mailbox_id="mb-1",
            subject="Password reset request",
            sender_name="Jordan",
            sender_address="jordan@example.com",
            received_at=now,
            captured_at=now,
            due_at=now + timedelta(minutes=15),
            status="pending",
            version=1,
        ))
        self.session.commit()

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    def test_acknowledgement_commits_state_audit_and_outbox_together(self):
        now = datetime.now(timezone.utc)
        delivery = acknowledge_delivery(
            self.session,
            "delivery-1",
            3,
            "Supervisor",
            now=now,
            actor_id="11111111-2222-3333-4444-555555555555",
        )

        self.assertEqual(delivery.status, "acknowledged")
        self.assertEqual(delivery.acknowledged_by, "Supervisor")
        self.assertEqual(delivery.acknowledged_at, now)
        self.assertEqual(delivery.version, 4)
        audit = self.session.scalar(select(AuditEvent))
        outbox = self.session.scalar(select(OutboxEvent))
        self.assertEqual(audit.event_type, "mail.email.acknowledged")
        self.assertEqual(audit.actor_id, "11111111-2222-3333-4444-555555555555")
        self.assertTrue(audit.event_data["breached"])
        self.assertEqual(outbox.event_type, audit.event_type)

    def test_duplicate_acknowledgement_does_not_replace_first_actor(self):
        original_time = datetime.now(timezone.utc)
        acknowledge_delivery(self.session, "delivery-1", 3, "First", now=original_time)

        result = acknowledge_delivery(
            self.session,
            "delivery-1",
            3,
            "Second",
            now=original_time + timedelta(minutes=1),
        )

        self.assertEqual(result.acknowledged_by, "First")
        self.assertEqual(result.acknowledged_at, original_time)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(AuditEvent)), 1)

    def test_idempotency_key_replays_ack_without_duplicate_events(self):
        acknowledge_delivery(
            self.session,
            "delivery-1",
            3,
            "Supervisor",
            idempotency_key="ack-request-1",
        )
        replay = acknowledge_delivery(
            self.session,
            "delivery-1",
            3,
            "Another actor",
            idempotency_key="ack-request-1",
        )
        self.assertEqual(replay.acknowledged_by, "Supervisor")
        self.assertEqual(self.session.scalar(select(func.count()).select_from(AuditEvent)), 1)

        with self.assertRaises(WorkflowError) as raised:
            acknowledge_delivery(
                self.session,
                "delivery-2",
                1,
                "Supervisor",
                idempotency_key="ack-request-1",
            )
        self.assertEqual(raised.exception.status_code, 409)

    def test_stale_pending_version_conflicts(self):
        with self.assertRaises(WorkflowError) as raised:
            acknowledge_delivery(self.session, "delivery-1", 2, "Supervisor")
        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(self.session.get(Delivery, "delivery-1").status, "pending")

    def test_reopen_requires_reason_and_keeps_original_due_time(self):
        acknowledged = acknowledge_delivery(self.session, "delivery-1", 3, "Supervisor")
        original_due_at = acknowledged.due_at

        with self.assertRaises(WorkflowError) as raised:
            reopen_delivery(self.session, "delivery-1", 4, "Supervisor", "  ")
        self.assertEqual(raised.exception.status_code, 422)

        reopened = reopen_delivery(
            self.session, "delivery-1", 4, "Supervisor", "Still requires follow-up"
        )
        self.assertEqual(reopened.status, "pending")
        self.assertIsNone(reopened.acknowledged_at)
        self.assertEqual(reopened.due_at, original_due_at)
        self.assertEqual(reopened.reopen_cycle, 1)
        events = self.session.scalars(
            select(AuditEvent).order_by(AuditEvent.occurred_at)
        ).all()
        self.assertEqual(events[-1].event_type, "mail.email.reopened")
        self.assertEqual(events[-1].reason, "Still requires follow-up")


if __name__ == "__main__":
    unittest.main()
