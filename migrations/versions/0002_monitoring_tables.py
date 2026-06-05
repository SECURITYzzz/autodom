"""monitoring tables: attacks, license_entries

Revision ID: 0002
Revises: 0001
Create Date: 2026-04-24

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "attacks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "competitor_id",
            sa.Integer(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("competitor_inn", sa.String(length=16), nullable=False),
        sa.Column("competitor_name", sa.String(length=512), nullable=True),
        sa.Column("contract_number", sa.String(length=128), nullable=False),
        sa.Column("contract_date", sa.Date(), nullable=True),
        sa.Column("managed_date_start", sa.Date(), nullable=True),
        sa.Column("managed_date_end", sa.Date(), nullable=True),
        sa.Column("published_date", sa.Date(), nullable=True),
        sa.Column("house_guid", sa.String(length=64), nullable=False),
        sa.Column("house_address", sa.String(length=1024), nullable=False),
        sa.Column("public_url", sa.String(length=512), nullable=True),
        sa.Column("detected_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint(
            "competitor_inn", "contract_number", "house_guid",
            name="uq_attacks_contract",
        ),
    )
    op.create_index("ix_attacks_competitor_id", "attacks", ["competitor_id"])
    op.create_index("ix_attacks_competitor_inn", "attacks", ["competitor_inn"])
    op.create_index("ix_attacks_house_guid", "attacks", ["house_guid"])
    op.create_index("ix_attacks_published_date", "attacks", ["published_date"])
    op.create_index("ix_attacks_detected_at", "attacks", ["detected_at"])

    op.create_table(
        "license_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Integer(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("organization_inn", sa.String(length=16), nullable=False),
        sa.Column("organization_name", sa.String(length=512), nullable=True),
        sa.Column("gis_guid", sa.String(length=64), nullable=False),
        sa.Column("entry_type_code", sa.String(length=64), nullable=False),
        sa.Column("entry_type_name", sa.String(length=256), nullable=True),
        sa.Column("publish_date", sa.DateTime(), nullable=True),
        sa.Column("house_address", sa.String(length=1024), nullable=True),
        sa.Column("is_actual", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("public_url", sa.String(length=512), nullable=True),
        sa.Column("detected_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("gis_guid", name="uq_license_entries_guid"),
    )
    op.create_index("ix_license_entries_organization_id", "license_entries", ["organization_id"])
    op.create_index("ix_license_entries_publish_date", "license_entries", ["publish_date"])
    op.create_index("ix_license_entries_detected_at", "license_entries", ["detected_at"])


def downgrade() -> None:
    op.drop_index("ix_license_entries_detected_at", table_name="license_entries")
    op.drop_index("ix_license_entries_publish_date", table_name="license_entries")
    op.drop_index("ix_license_entries_organization_id", table_name="license_entries")
    op.drop_table("license_entries")

    op.drop_index("ix_attacks_detected_at", table_name="attacks")
    op.drop_index("ix_attacks_published_date", table_name="attacks")
    op.drop_index("ix_attacks_house_guid", table_name="attacks")
    op.drop_index("ix_attacks_competitor_inn", table_name="attacks")
    op.drop_index("ix_attacks_competitor_id", table_name="attacks")
    op.drop_table("attacks")
