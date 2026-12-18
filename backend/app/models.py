from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from .database import Base


class UTCDateTime(TypeDecorator):
    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, _dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def process_result_value(self, value, _dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def new_id() -> str:
    return str(uuid4())


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Mailbox(Base):
    __tablename__ = "mailboxes"
    __table_args__ = (
        CheckConstraint("ack_sla_seconds > 0", name="ck_mailbox_positive_sla"),
        UniqueConstraint("email", name="uq_mailboxes_email"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="microsoft365")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    health_status: Mapped[str] = mapped_column(String(32), nullable=False, default="not_configured")
    last_successful_sync_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    ack_sla_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=900)
    deliveries: Mapped[list["Delivery"]] = relationship(back_populates="mailbox")
    grants: Mapped[list["MailboxGrant"]] = relationship(back_populates="mailbox")
    sync_cursors: Mapped[list["GraphSyncCursor"]] = relationship(back_populates="mailbox")


class GraphSyncCursor(Base):
    __tablename__ = "graph_sync_cursors"
    __table_args__ = (
        CheckConstraint("folder_id <> ''", name="ck_graph_sync_cursor_folder_id"),
        UniqueConstraint("mailbox_id", "folder_id", name="uq_graph_sync_cursor_mailbox_folder"),
        Index("ix_graph_sync_cursor_enabled", "enabled", "mailbox_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    mailbox_id: Mapped[str] = mapped_column(
        ForeignKey("mail_monitor.mailboxes.id", name="fk_graph_sync_cursors_mailbox_id"),
        nullable=False,
    )
    folder_id: Mapped[str] = mapped_column(String(512), nullable=False)
    folder_name: Mapped[str] = mapped_column(String(160), nullable=False)
    initial_sync_from: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    delta_link: Mapped[str | None] = mapped_column(Text())
    last_successful_sync_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_error: Mapped[str | None] = mapped_column(String(1000))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    mailbox: Mapped[Mailbox] = relationship(back_populates="sync_cursors")


class MailboxGrant(Base):
    __tablename__ = "mailbox_grants"
    __table_args__ = (
        CheckConstraint("principal_type IN ('user', 'group')", name="ck_mailbox_grant_principal_type"),
        CheckConstraint(
            "role IN ('engineer', 'supervisor', 'admin', 'management_tv')",
            name="ck_mailbox_grant_role",
        ),
        UniqueConstraint(
            "tenant_id",
            "principal_type",
            "principal_id",
            "mailbox_id",
            "role",
            name="uq_mailbox_grant_principal_scope_role",
        ),
        Index("ix_mailbox_grant_principal", "tenant_id", "principal_type", "principal_id", "enabled"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    principal_type: Mapped[str] = mapped_column(String(16), nullable=False)
    principal_id: Mapped[str] = mapped_column(String(36), nullable=False)
    mailbox_id: Mapped[str] = mapped_column(
        ForeignKey("mail_monitor.mailboxes.id", name="fk_mailbox_grants_mailbox_id"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    can_view_mail: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    can_acknowledge: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    can_reopen: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    can_export: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    can_configure: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    mailbox: Mapped[Mailbox] = relationship(back_populates="grants")


class Delivery(Base):
    __tablename__ = "deliveries"
    __table_args__ = (
        UniqueConstraint("mailbox_id", "provider_message_id", name="uq_delivery_mailbox_provider_message"),
        Index("ix_delivery_mailbox_status_due", "mailbox_id", "status", "due_at"),
        Index("ix_delivery_received_id", "received_at", "id"),
        CheckConstraint(
            "status IN ('pending', 'acknowledged', 'excluded')",
            name="ck_delivery_status",
        ),
        CheckConstraint(
            "(status = 'acknowledged' AND acknowledged_at IS NOT NULL AND acknowledged_by IS NOT NULL) "
            "OR (status != 'acknowledged' AND acknowledged_at IS NULL AND acknowledged_by IS NULL)",
            name="ck_delivery_ack_fields",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    mailbox_id: Mapped[str] = mapped_column(
        ForeignKey("mail_monitor.mailboxes.id", name="fk_deliveries_mailbox_id"),
        nullable=False,
    )
    provider_message_id: Mapped[str | None] = mapped_column(String(512))
    subject: Mapped[str] = mapped_column(String(998), nullable=False)
    sender_name: Mapped[str] = mapped_column(String(200), nullable=False)
    sender_address: Mapped[str] = mapped_column(String(254), nullable=False)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    due_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    outlook_url: Mapped[str | None] = mapped_column(String(2048))
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    acknowledged_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    acknowledged_by: Mapped[str | None] = mapped_column(String(200))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    reopen_cycle: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    mailbox: Mapped[Mailbox] = relationship(back_populates="deliveries")
    audit_events: Mapped[list["AuditEvent"]] = relationship(back_populates="delivery")


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_occurred_id", "occurred_at", "id"),
        UniqueConstraint("idempotency_key", name="uq_audit_idempotency_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    actor_id: Mapped[str | None] = mapped_column(String(36))
    delivery_id: Mapped[str] = mapped_column(
        ForeignKey("mail_monitor.deliveries.id", name="fk_audit_events_delivery_id"),
        nullable=False,
    )
    actor: Mapped[str] = mapped_column(String(200), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    old_state: Mapped[str] = mapped_column(String(24), nullable=False)
    new_state: Mapped[str] = mapped_column(String(24), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    reason: Mapped[str | None] = mapped_column(String(2000))
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    event_data: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    delivery: Mapped[Delivery] = relationship(back_populates="audit_events")


class OutboxEvent(Base):
    __tablename__ = "outbox_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    aggregate_id: Mapped[str] = mapped_column(String(36), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    dispatched_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
