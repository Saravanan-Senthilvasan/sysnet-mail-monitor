"""Create the mail-monitor module schema and tables."""

from alembic import op
import sqlalchemy as sa


revision = "202612170001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    schema = "mail_monitor" if op.get_bind().dialect.name == "postgresql" else None
    if schema:
        op.execute("CREATE SCHEMA IF NOT EXISTS mail_monitor")

    mailbox_ref = f"{schema}.mailboxes.id" if schema else "mailboxes.id"
    delivery_ref = f"{schema}.deliveries.id" if schema else "deliveries.id"

    op.create_table(
        "mailboxes",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("health_status", sa.String(length=32), nullable=False),
        sa.Column("last_successful_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ack_sla_seconds", sa.Integer(), nullable=False),
        sa.CheckConstraint("ack_sla_seconds > 0", name="ck_mailbox_positive_sla"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email", name="uq_mailboxes_email"),
        schema=schema,
    )
    op.create_table(
        "deliveries",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("mailbox_id", sa.String(length=36), nullable=False),
        sa.Column("provider_message_id", sa.String(length=512), nullable=True),
        sa.Column("subject", sa.String(length=998), nullable=False),
        sa.Column("sender_name", sa.String(length=200), nullable=False),
        sa.Column("sender_address", sa.String(length=254), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_read", sa.Boolean(), nullable=False),
        sa.Column("outlook_url", sa.String(length=2048), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_by", sa.String(length=200), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("reopen_cycle", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'acknowledged', 'excluded')",
            name="ck_delivery_status",
        ),
        sa.CheckConstraint(
            "(status = 'acknowledged' AND acknowledged_at IS NOT NULL AND acknowledged_by IS NOT NULL) "
            "OR (status != 'acknowledged' AND acknowledged_at IS NULL AND acknowledged_by IS NULL)",
            name="ck_delivery_ack_fields",
        ),
        sa.ForeignKeyConstraint(
            ["mailbox_id"], [mailbox_ref], name="fk_deliveries_mailbox_id"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "mailbox_id",
            "provider_message_id",
            name="uq_delivery_mailbox_provider_message",
        ),
        schema=schema,
    )
    op.create_index(
        "ix_delivery_mailbox_status_due",
        "deliveries",
        ["mailbox_id", "status", "due_at"],
        schema=schema,
    )
    op.create_index(
        "ix_delivery_received_id",
        "deliveries",
        ["received_at", "id"],
        schema=schema,
    )
    op.create_table(
        "audit_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("delivery_id", sa.String(length=36), nullable=False),
        sa.Column("actor", sa.String(length=200), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("old_state", sa.String(length=24), nullable=False),
        sa.Column("new_state", sa.String(length=24), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.String(length=2000), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("event_data", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["delivery_id"], [delivery_ref], name="fk_audit_events_delivery_id"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key", name="uq_audit_idempotency_key"),
        schema=schema,
    )
    op.create_index(
        "ix_audit_occurred_id",
        "audit_events",
        ["occurred_at", "id"],
        schema=schema,
    )
    op.create_table(
        "outbox_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column("aggregate_id", sa.String(length=36), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        schema=schema,
    )


def downgrade():
    schema = "mail_monitor" if op.get_bind().dialect.name == "postgresql" else None
    op.drop_table("outbox_events", schema=schema)
    op.drop_index("ix_audit_occurred_id", table_name="audit_events", schema=schema)
    op.drop_table("audit_events", schema=schema)
    op.drop_index("ix_delivery_received_id", table_name="deliveries", schema=schema)
    op.drop_index("ix_delivery_mailbox_status_due", table_name="deliveries", schema=schema)
    op.drop_table("deliveries", schema=schema)
    op.drop_table("mailboxes", schema=schema)
    if schema:
        op.execute("DROP SCHEMA mail_monitor")
