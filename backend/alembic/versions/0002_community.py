"""Google sign-in and moderation

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("users", "password_hash", existing_type=sa.String(255), nullable=True)
    op.add_column("users", sa.Column("google_sub", sa.String(255), nullable=True))
    op.create_unique_constraint("users_google_sub_key", "users", ["google_sub"])
    op.add_column("users", sa.Column("can_upload", sa.Boolean(), nullable=False, server_default=sa.true()))

    op.add_column("ingredients", sa.Column("created_by", sa.Integer(), nullable=True))
    op.create_foreign_key("ingredients_created_by_fkey", "ingredients", "users", ["created_by"], ["id"],
                          ondelete="SET NULL")
    op.add_column("ingredients", sa.Column("reviewed", sa.Boolean(), nullable=False, server_default=sa.true()))

    op.add_column("recipes", sa.Column("hidden_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("recipes", sa.Column("hidden_reason", sa.String(300), nullable=True))
    op.add_column("recipes", sa.Column("approved_hash", sa.String(64), nullable=True))

    op.create_table(
        "reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("recipe_id", sa.Integer(), sa.ForeignKey("recipes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("recipe_id", "user_id"),
    )
    op.create_index("ix_reports_recipe_id", "reports", ["recipe_id"])


def downgrade() -> None:
    op.drop_table("reports")
    for column in ("approved_hash", "hidden_reason", "hidden_at"):
        op.drop_column("recipes", column)
    op.drop_column("ingredients", "reviewed")
    op.drop_constraint("ingredients_created_by_fkey", "ingredients", type_="foreignkey")
    op.drop_column("ingredients", "created_by")
    op.drop_column("users", "can_upload")
    op.drop_constraint("users_google_sub_key", "users", type_="unique")
    op.drop_column("users", "google_sub")
    # fails while Google-only accounts exist
    op.alter_column("users", "password_hash", existing_type=sa.String(255), nullable=False)
