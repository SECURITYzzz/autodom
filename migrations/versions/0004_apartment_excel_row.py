"""apartment excel_row

Adds `apartments.excel_row` — 1-based Excel row of the source registry,
used by the scanned-ballots batch flow to match PDFs to apartments by
filename (port of ExcelParser.get_pdf_files from PRIME_Project).

Revision ID: 0004
Revises: 0003
Create Date: 2026-04-24

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "apartments",
        sa.Column("excel_row", sa.Integer(), nullable=True),
    )
    op.create_index("ix_apartments_excel_row", "apartments", ["excel_row"])


def downgrade() -> None:
    op.drop_index("ix_apartments_excel_row", table_name="apartments")
    op.drop_column("apartments", "excel_row")
