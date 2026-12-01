"""Dedicated Sketchbiz additive expense linkage, on the deployed ERP track."""
from alembic import op
import sqlalchemy as sa
revision = 'sbexpense0035'
down_revision = 'recipeops0034'
branch_labels = None
depends_on = None

def upgrade():
    bind = op.get_bind()
    if bind.scalar(sa.text('SELECT current_database()')) != 'sketchbiz_erp_db':
        raise RuntimeError('Dedicated Sketchbiz ERP database required')
    if bind.scalar(sa.text("SELECT count(*) FROM companies WHERE id = '1b8a1818-44d6-4d5f-9d22-e5e17b23c081'")) != 1:
        raise RuntimeError('Exact Sketchbiz company reference required')
    if bind.scalar(sa.text("SELECT count(*) FROM companies WHERE id != '1b8a1818-44d6-4d5f-9d22-e5e17b23c081'")):
        raise RuntimeError('Foreign company data: do not migrate')
    from app.migration_helpers.intake import upgrade as inbox
    from app.migration_helpers.intake_payable import upgrade as bridge
    inbox(op)
    bridge(op)

def downgrade():
    raise RuntimeError('Preserve append-only evidence; restore reviewed backup instead of destructive downgrade')
