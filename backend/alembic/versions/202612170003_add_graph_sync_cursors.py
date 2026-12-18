"""Add durable per-mailbox, per-folder Graph delta cursors."""

from alembic import op
import sqlalchemy as sa


revision = "202612170003"
down_revision = "202612170002"
branch_labels = None
depends_on = None


def upgrade():
    schema = "mail_monitor" if op.get_bind().dialect.name == "postgresql" else None
    mailbox_ref = f"{schema}.mailboxes.id" if schema else "mailboxes.id"
    op.create_table(
        "graph_sync_cursors",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("mailbox_id", sa.String(length=36), nullable=False),
        sa.Column("folder_id", sa.String(length=512), nullable=False),
        sa.Column("folder_name", sa.String(length=160), nullable=False),
        sa.Column("initial_sync_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("delta_link", sa.Text(), nullable=True),
        sa.Column("last_successful_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=1000), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.CheckConstraint("folder_id <> ''", name="ck_graph_sync_cursor_folder_id"),
        sa.ForeignKeyConstraint(
            ["mailbox_id"], [mailbox_ref], name="fk_graph_sync_cursors_mailbox_id"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "mailbox_id", "folder_id", name="uq_graph_sync_cursor_mailbox_folder"
        ),
        schema=schema,
    )
    op.create_index(
        "ix_graph_sync_cursor_enabled",
        "graph_sync_cursors",
        ["enabled", "mailbox_id"],
        schema=schema,
    )


def downgrade():
    schema = "mail_monitor" if op.get_bind().dialect.name == "postgresql" else None
    op.drop_index("ix_graph_sync_cursor_enabled", table_name="graph_sync_cursors", schema=schema)
    op.drop_table("graph_sync_cursors", schema=schema)
