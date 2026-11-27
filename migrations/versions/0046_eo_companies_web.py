"""eo_companies: companies found by a web search (Quick Start's fourth option)

Revision ID: 0046
Revises: 0045
Create Date: 2026-11-27 10:00:00.000000

Only our eo_ tables. The only change is which sources a company may have: existing rows are untouched. The schema is
the one this database uses (models.TABLE_SCHEMA: `outreach` in the shared database, the default schema in Coldbrew's own).
"""

from alembic import op

from models import TABLE_SCHEMA

revision = '0046'
down_revision = '0045'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(op.f('eo_companies_source_check'), 'eo_companies', schema=TABLE_SCHEMA, type_='check')
    op.create_check_constraint(
        op.f('eo_companies_source_check'), 'eo_companies', "source in ('lead_intel', 'apollo', 'google_maps', 'linkedin', 'web')", schema=TABLE_SCHEMA
    )


def downgrade() -> None:
    op.drop_constraint(op.f('eo_companies_source_check'), 'eo_companies', schema=TABLE_SCHEMA, type_='check')
    op.create_check_constraint(
        op.f('eo_companies_source_check'), 'eo_companies', "source in ('lead_intel', 'apollo', 'google_maps', 'linkedin')", schema=TABLE_SCHEMA
    )
