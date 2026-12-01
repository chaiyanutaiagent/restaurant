"""Nullable linkage on the existing AP invoice; no new financial ledger."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


def upgrade(op):
    op.add_column('supplier_invoices', sa.Column('intake_submission_id', UUID(as_uuid=True), nullable=True))
    op.add_column('supplier_invoices', sa.Column('source_journal_id', UUID(as_uuid=True), nullable=True))
    op.add_column('supplier_invoices', sa.Column('source_link_hash', sa.String(64), nullable=True))
    op.create_foreign_key('fk_supplier_invoice_intake', 'supplier_invoices', 'intake_submissions', ['intake_submission_id'], ['id'])
    op.create_foreign_key('fk_supplier_invoice_intake_journal', 'supplier_invoices', 'journal_entries', ['source_journal_id'], ['id'])
    op.create_unique_constraint('uq_supplier_invoice_intake_source', 'supplier_invoices', ['company_id', 'intake_submission_id'])
    op.create_unique_constraint('uq_supplier_invoice_intake_journal', 'supplier_invoices', ['company_id', 'source_journal_id'])
    op.create_check_constraint(op.f('ck_supplier_invoices_intake_source_complete'), 'supplier_invoices',
        '(intake_submission_id IS NULL AND source_journal_id IS NULL AND source_link_hash IS NULL) OR '
        '(intake_submission_id IS NOT NULL AND source_journal_id IS NOT NULL AND source_link_hash IS NOT NULL)')


def downgrade(op):
    for name, type_ in [('ck_supplier_invoices_intake_source_complete', 'check'),
        ('uq_supplier_invoice_intake_source', 'unique'), ('uq_supplier_invoice_intake_journal', 'unique'),
        ('fk_supplier_invoice_intake', 'foreignkey'), ('fk_supplier_invoice_intake_journal', 'foreignkey')]:
        op.drop_constraint(name, 'supplier_invoices', type_=type_)
    for column in ['source_link_hash', 'source_journal_id', 'intake_submission_id']:
        op.drop_column('supplier_invoices', column)
