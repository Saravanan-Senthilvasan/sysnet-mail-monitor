import os
from datetime import datetime, timedelta, timezone
import unittest
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

os.environ.setdefault("DATABASE_URL", "sqlite://")

from backend.app.authorization import resolve_mailbox_access
from backend.app.database import Base
from backend.app.main import _require_delivery_grant, dashboard, get_mailbox
from backend.app.models import Delivery, Mailbox, MailboxGrant
from backend.app.workflow import WorkflowError


TENANT_ID = "11111111-2222-3333-4444-555555555555"
USER_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
GROUP_ID = "99999999-8888-7777-6666-555555555555"


class MailboxAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        ).execution_options(schema_translate_map={"mail_monitor": None})
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine, expire_on_commit=False)
        self.session.add_all([
            Mailbox(
                id="mailbox-a",
                name="Helpdesk A",
                email="helpdesk-a@example.com",
                category="Helpdesk",
                ack_sla_seconds=900,
            ),
            Mailbox(
                id="mailbox-b",
                name="Helpdesk B",
                email="helpdesk-b@example.com",
                category="Helpdesk",
                ack_sla_seconds=900,
            ),
        ])
        self.session.add_all([
            MailboxGrant(
                id=str(uuid4()),
                tenant_id=TENANT_ID,
                principal_type="user",
                principal_id=USER_ID,
                mailbox_id="mailbox-a",
                role="engineer",
                can_view_mail=True,
                can_acknowledge=True,
            ),
            MailboxGrant(
                id=str(uuid4()),
                tenant_id=TENANT_ID,
                principal_type="group",
                principal_id=GROUP_ID,
                mailbox_id="mailbox-b",
                role="supervisor",
                can_view_mail=True,
                can_acknowledge=True,
                can_reopen=True,
            ),
        ])
        self.session.commit()

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    def test_user_and_group_grants_are_limited_to_assigned_mailboxes(self):
        access = resolve_mailbox_access(self.session, {
            "tid": TENANT_ID,
            "oid": USER_ID,
            "groups": [GROUP_ID],
        })

        self.assertEqual(access.view_ids, {"mailbox-a", "mailbox-b"})
        self.assertEqual(access.acknowledge_ids, {"mailbox-a", "mailbox-b"})
        self.assertEqual(access.reopen_ids, {"mailbox-b"})
        self.assertEqual(access.history_own_ids, {"mailbox-a"})
        self.assertEqual(access.history_all_ids, {"mailbox-b"})

    def test_unassigned_user_has_no_mailbox_access(self):
        access = resolve_mailbox_access(self.session, {
            "tid": TENANT_ID,
            "oid": str(uuid4()),
            "groups": [],
        })

        self.assertEqual(access.view_ids, set())
        self.assertEqual(access.acknowledge_ids, set())
        self.assertEqual(access.reopen_ids, set())

    def test_grants_from_another_tenant_do_not_apply(self):
        access = resolve_mailbox_access(self.session, {
            "tid": "22222222-3333-4444-5555-666666666666",
            "oid": USER_ID,
            "groups": [GROUP_ID],
        })

        self.assertEqual(access.view_ids, set())

    def test_tv_grant_is_aggregate_only(self):
        tv_user = str(uuid4())
        self.session.add(MailboxGrant(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            principal_type="user",
            principal_id=tv_user,
            mailbox_id="mailbox-a",
            role="management_tv",
            can_view_mail=True,
        ))
        self.session.commit()

        access = resolve_mailbox_access(self.session, {
            "tid": TENANT_ID,
            "oid": tv_user,
            "groups": [],
        })

        self.assertEqual(access.view_ids, set())
        self.assertEqual(access.aggregate_mailbox_ids, {"mailbox-a"})

    def test_dashboard_and_mailbox_routes_only_return_explicitly_granted_mailboxes(self):
        user = {"tid": TENANT_ID, "oid": USER_ID}

        result = dashboard(self.session, user)

        self.assertEqual(result["totalMailboxes"], 1)
        self.assertEqual([item["id"] for item in result["mailboxes"]], ["mailbox-a"])
        with self.assertRaises(WorkflowError) as raised:
            get_mailbox("mailbox-b", self.session, user)
        self.assertEqual(raised.exception.status_code, 404)

    def test_delivery_action_grants_require_both_mailbox_view_and_action_scope(self):
        now = datetime.now(timezone.utc)
        self.session.add(Delivery(
            id="delivery-b",
            mailbox_id="mailbox-b",
            subject="Private mailbox item",
            sender_name="Sender",
            sender_address="sender@example.com",
            received_at=now,
            captured_at=now,
            due_at=now + timedelta(minutes=15),
            status="pending",
        ))
        self.session.commit()

        with self.assertRaises(WorkflowError) as raised:
            _require_delivery_grant(
                self.session,
                "delivery-b",
                {"mailbox-a"},
                {"mailbox-b"},
            )
        self.assertEqual(raised.exception.status_code, 404)
        with self.assertRaises(WorkflowError) as raised:
            _require_delivery_grant(
                self.session,
                "delivery-b",
                {"mailbox-b"},
                {"mailbox-a"},
            )
        self.assertEqual(raised.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
