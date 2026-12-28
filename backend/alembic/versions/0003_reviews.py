"""Thumbs up and down, and comments

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _fk(name: str, target: str, **kwargs) -> sa.Column:
    return sa.Column(name, sa.Integer(), sa.ForeignKey(target, ondelete="CASCADE"), nullable=False, **kwargs)


def upgrade() -> None:
    op.create_table(
        "recipe_ratings",
        _fk("recipe_id", "recipes.id", primary_key=True),
        _fk("user_id", "users.id", primary_key=True),
        sa.Column("value", sa.SmallInteger(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("value IN (-1, 1)", name="recipe_ratings_value"),
    )
    op.create_index("ix_recipe_ratings_user_id", "recipe_ratings", ["user_id"])

    op.create_table(
        "recipe_comments",
        sa.Column("id", sa.Integer(), primary_key=True),
        _fk("recipe_id", "recipes.id"),
        _fk("user_id", "users.id"),
        sa.Column("body", sa.String(1000), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("hidden_reason", sa.String(300), nullable=True),
    )
    op.create_index("ix_recipe_comments_recipe_id", "recipe_comments", ["recipe_id"])
    op.create_index("ix_recipe_comments_user_id", "recipe_comments", ["user_id"])

    op.create_table(
        "comment_reports",
        _fk("comment_id", "recipe_comments.id", primary_key=True),
        _fk("user_id", "users.id", primary_key=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    for table in ("comment_reports", "recipe_comments", "recipe_ratings"):
        op.drop_table(table)
