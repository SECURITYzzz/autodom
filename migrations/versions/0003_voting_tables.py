"""voting tables: votings, apartments

Revision ID: 0003
Revises: 0002
Create Date: 2026-04-24

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


VOTING_STATUS_VALUES = (
    "draft",
    "registry_loaded",
    "ballots_loaded",
    "submitting",
    "submitted",
    "failed",
)
VOTE_VALUES = ("not_voted", "for", "against", "abstain")


def upgrade() -> None:
    voting_status = sa.Enum(*VOTING_STATUS_VALUES, name="votingstatus")
    vote = sa.Enum(*VOTE_VALUES, name="vote")
    voting_status.create(op.get_bind(), checkfirst=True)
    vote.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "votings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "house_id",
            sa.Integer(),
            sa.ForeignKey("houses.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("voting_guid", sa.String(length=64), nullable=True),
        sa.Column("total_house_area", sa.Float(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(*VOTING_STATUS_VALUES, name="votingstatus", create_type=False),
            nullable=False,
            server_default="draft",
        ),
        sa.Column("error_message", sa.String(length=2048), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_votings_house_id", "votings", ["house_id"])
    op.create_index("ix_votings_voting_guid", "votings", ["voting_guid"])

    op.create_table(
        "apartments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "voting_id",
            sa.Integer(),
            sa.ForeignKey("votings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("number", sa.String(length=32), nullable=False),
        sa.Column("last_name", sa.String(length=128), nullable=True),
        sa.Column("first_name", sa.String(length=128), nullable=True),
        sa.Column("middle_name", sa.String(length=128), nullable=True),
        sa.Column("snils", sa.String(length=16), nullable=True),
        sa.Column("area", sa.Float(), nullable=True),
        sa.Column("share", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("ownership_type", sa.String(length=32), nullable=True),
        sa.Column("registration_number", sa.String(length=128), nullable=True),
        sa.Column("registration_date", sa.String(length=32), nullable=True),
        sa.Column("ballot_file", sa.String(length=512), nullable=True),
        sa.Column(
            "vote",
            sa.Enum(*VOTE_VALUES, name="vote", create_type=False),
            nullable=False,
            server_default="not_voted",
        ),
        sa.Column("submitted_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_apartments_voting_id", "apartments", ["voting_id"])


def downgrade() -> None:
    op.drop_index("ix_apartments_voting_id", table_name="apartments")
    op.drop_table("apartments")

    op.drop_index("ix_votings_voting_guid", table_name="votings")
    op.drop_index("ix_votings_house_id", table_name="votings")
    op.drop_table("votings")

    sa.Enum(name="vote").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="votingstatus").drop(op.get_bind(), checkfirst=True)
