"""Add per-mailbox grants and immutable audit actor IDs."""

from alembic import op
import sqlalchemy as sa


revision = "202612170002"
down_revision = "202612170001"
branch_labels = None
depends_on = None


def upgrade():
    schema = "mail_monitor" if op.get_bind().dialect.name == "postgresql" else None
    mailbox_ref = f"{schema}.mailboxes.id" if schema else "mailboxes.id"
    op.create_table(
        "mailbox_grants",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("principal_type", sa.String(length=16), nullable=False),
        sa.Column("principal_id", sa.String(length=36), nullable=False),
        sa.Column("mailbox_id", sa.String(length=36), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("can_view_mail", sa.Boolean(), nullable=False),
        sa.Column("can_acknowledge", sa.Boolean(), nullable=False),
        sa.Column("can_reopen", sa.Boolean(), nullable=False),
        sa.Column("can_export", sa.Boolean(), nullable=False),
        sa.Column("can_configure", sa.Boolean(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "principal_type IN ('user', 'group')",
            name="ck_mailbox_grant_principal_type",
        ),
        sa.CheckConstraint(
            "role IN ('engineer', 'supervisor', 'admin', 'management_tv')",
            name="ck_mailbox_grant_role",
        ),
        sa.ForeignKeyConstraint(
            ["mailbox_id"], [mailbox_ref], name="fk_mailbox_grants_mailbox_id"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "principal_type",
            "principal_id",
            "mailbox_id",
            "role",
            name="uq_mailbox_grant_principal_scope_role",
        ),
        schema=schema,
    )
    op.create_index(
        "ix_mailbox_grant_principal",
        "mailbox_grants",
        ["tenant_id", "principal_type", "principal_id", "enabled"],
        schema=schema,
    )
    op.add_column(
        "audit_events",
        sa.Column("actor_id", sa.String(length=36), nullable=True),
        schema=schema,
    )


def downgrade():
    schema = "mail_monitor" if op.get_bind().dialect.name == "postgresql" else None
    op.drop_column("audit_events", "actor_id", schema=schema)
    op.drop_index("ix_mailbox_grant_principal", table_name="mailbox_grants", schema=schema)
    op.drop_table("mailbox_grants", schema=schema)
