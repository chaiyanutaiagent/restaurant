"""Explicit additive inbox DDL shared by legacy and restaurant migration tracks."""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg


def common():
    return [sa.Column('id', pg.UUID(as_uuid=True), primary_key=True),
            sa.Column('company_id', pg.UUID(as_uuid=True), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())]


def upgrade(op):
    op.create_table('intake_submissions', *common(),
        sa.Column('branch_id', pg.UUID(as_uuid=True)), sa.Column('brand_id', pg.UUID(as_uuid=True)),
        sa.Column('submitted_by', pg.UUID(as_uuid=True), nullable=False),
        sa.Column('request_id', pg.UUID(as_uuid=True), nullable=False),
        sa.Column('payload_hash', sa.String(64), nullable=False),
        sa.Column('duplicate_key', sa.String(64), nullable=False),
        sa.Column('original_text', sa.Text(), nullable=False),
        sa.Column('classification', sa.JSON(), nullable=False),
        sa.Column('status', sa.String(30), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('admin_confirmed_by', pg.UUID(as_uuid=True)),
        sa.Column('accounting_confirmed_by', pg.UUID(as_uuid=True)),
        sa.UniqueConstraint('company_id', 'request_id', name='uq_intake_company_request'),
        sa.CheckConstraint('version > 0', name='intake_version_positive'),
        sa.CheckConstraint("status IN ('draft','admin_pending','submitter_action','accounting_pending','accounting_confirmed','rejected','cancelled')", name='intake_status_valid'))
    op.create_table('intake_events', *common(),
        sa.Column('submission_id', pg.UUID(as_uuid=True), sa.ForeignKey('intake_submissions.id'), nullable=False),
        sa.Column('actor_id', pg.UUID(as_uuid=True), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('action', sa.String(40), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('snapshot', sa.JSON(), nullable=False),
        sa.UniqueConstraint('submission_id', 'version', name='uq_intake_event_version'))
    op.create_table('intake_evidence', *common(),
        sa.Column('submission_id', pg.UUID(as_uuid=True), sa.ForeignKey('intake_submissions.id'), nullable=False),
        sa.Column('request_id', pg.UUID(as_uuid=True), nullable=False),
        sa.Column('uploaded_by', pg.UUID(as_uuid=True), nullable=False),
        sa.Column('sha256', sa.String(64), nullable=False),
        sa.Column('media_type', sa.String(30), nullable=False),
        sa.Column('content', sa.LargeBinary(), nullable=False),
        sa.UniqueConstraint('submission_id', 'request_id', name='uq_intake_evidence_request'),
        sa.CheckConstraint('octet_length(content) BETWEEN 1 AND 5242880', name='intake_evidence_size'))
    op.create_table('intake_exports', *common(),
        sa.Column('request_id', pg.UUID(as_uuid=True), nullable=False),
        sa.Column('created_by', pg.UUID(as_uuid=True), nullable=False),
        sa.Column('payload_hash', sa.String(64), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('snapshots', sa.JSON(), nullable=False),
        sa.UniqueConstraint('company_id', 'request_id', name='uq_intake_export_request'))
    for table, columns in {
        'intake_submissions': ['company_id', 'duplicate_key', 'status'],
        'intake_events': ['company_id', 'submission_id'],
        'intake_evidence': ['company_id', 'submission_id', 'sha256'],
        'intake_exports': ['company_id'],
    }.items():
        for column in columns:
            op.create_index(f'ix_{table}_{column}', table, [column])
    op.execute('''CREATE FUNCTION intake_immutable_record() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Intake evidence, events and exports are append only'; END; $$''')
    for table in ('intake_events', 'intake_evidence', 'intake_exports'):
        op.execute(f'CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON {table} FOR EACH STATEMENT EXECUTE FUNCTION intake_immutable_record()')


def downgrade(op):
    for table in ('intake_exports', 'intake_evidence', 'intake_events', 'intake_submissions'):
        op.drop_table(table)
    op.execute('DROP FUNCTION intake_immutable_record()')
