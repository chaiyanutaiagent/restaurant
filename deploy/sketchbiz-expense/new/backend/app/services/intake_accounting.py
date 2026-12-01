"""Intake adapter for the existing ERP journal service. Caller owns the transaction."""
from datetime import date
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select

from app.models.accounting import JournalEntry
from app.models.audit import AuditLog
from app.schemas.accounting import CreateJournalEntryRequest
from app.services.accounting_service import AccountingService
from app.services.intake_policy import permitted, validate_classification
from app.utils.posting_rules import PostingLine


def require_posting_access(current):
    # Intake classification permission does not grant accounting write/read rights.
    for permission in ('intake.accounting.review', 'accounting.invoice.create', 'accounting.report.view'):
        if not permitted(current.permissions, permission):
            raise HTTPException(403, detail={'code': 'accounting_permission_required'})


def conflict(code):
    raise HTTPException(409, detail={'code': code})


async def confirm(db, current, row, data, posting):
    """Return proof without committing: journal, source state and event commit together."""
    require_posting_access(current)
    if posting is None:
        conflict('posting_decision_required')
    service = AccountingService(db)
    if posting.existing_entry_number:
        entry_id = await db.scalar(select(JournalEntry.id).where(
            JournalEntry.company_id == row.company_id,
            JournalEntry.branch_id == row.branch_id,
            JournalEntry.entry_number == posting.existing_entry_number,
            JournalEntry.is_posted.is_(True), JournalEntry.is_reversed.is_(False),
        ).with_for_update())
        if entry_id is None:
            conflict('journal_not_available_in_submission_scope')
        entry = await service.get_entry(entry_id, row.company_id)
        debit_codes = {line.account.code for line in entry.lines if line.debit_amount > 0}
        if not debit_codes:
            conflict('journal_has_no_debit')
        if data.get('account_code') and data['account_code'] not in debit_codes:
            conflict('classification_account_mismatch')
        data['account_code'] = data.get('account_code') or next(
            line.account.code for line in entry.lines if line.debit_amount > 0)
        validate_classification(data)
        mode = 'linked_existing'
    else:
        if data['category'] == 'supporting_document':
            conflict('supporting_document_requires_existing_journal')
        request = CreateJournalEntryRequest(entry_date=data['accounting_date'],
            branch_id=row.branch_id, description=data['description'], lines=posting.lines)
        service._ensure_balanced_request(request)
        total = sum((line.debit_amount for line in posting.lines), Decimal('0'))
        if total != Decimal(data['total_amount']):
            conflict('journal_total_mismatch')
        accounts = await service._load_manual_accounts(row.company_id, [line.account_id for line in posting.lines])
        if any(not account.is_active for account in accounts.values()):
            conflict('journal_account_unavailable')
        debit_codes = {accounts[line.account_id].code for line in posting.lines if line.debit_amount > 0}
        if data.get('account_code') and data['account_code'] not in debit_codes:
            conflict('classification_account_mismatch')
        data['account_code'] = data.get('account_code') or next(
            accounts[line.account_id].code for line in posting.lines if line.debit_amount > 0)
        validate_classification(data)
        existing = await db.scalar(select(JournalEntry.id).where(
            JournalEntry.company_id == row.company_id, JournalEntry.entry_type == 'manual',
            JournalEntry.reference_type == 'IntakeSubmission', JournalEntry.reference_id == str(row.id)))
        if existing is not None:
            conflict('source_journal_exists_without_confirmation')
        # One journal per source, protected by the existing source lock and unique key.
        # Never call create_manual_entry: it commits before the intake event is durable.
        entry = await service._post_entry(company_id=row.company_id, branch_id=row.branch_id,
            user_id=current.user_id, entry_date=date.fromisoformat(data['accounting_date']),
            entry_type='manual', description=data['description'],
            lines=[PostingLine(accounts[line.account_id].code, line.debit_amount,
                line.credit_amount, line.description or data['description']) for line in posting.lines],
            reference_type='IntakeSubmission', reference_id=str(row.id))
        if entry.is_reversed:
            conflict('source_journal_reversed')
        mode = 'posted'
    proof = {'id': str(entry.id), 'number': entry.entry_number, 'mode': mode,
             'confirmed_by': str(current.user_id)}
    db.add(AuditLog(company_id=row.company_id, branch_id=row.branch_id,
        user_id=current.user_id, action='intake.accounting.confirm',
        resource='IntakeSubmission', resource_id=str(row.id), new_value=proof))
    return proof


async def entry_status(db, row, proof):
    """Reversals use the existing accounting UI; never claim a reversed entry is active."""
    import uuid
    entry = await db.scalar(select(JournalEntry).where(
        JournalEntry.id == uuid.UUID(proof['id']), JournalEntry.company_id == row.company_id,
        JournalEntry.branch_id == row.branch_id))
    if entry is None:
        conflict('linked_journal_missing')
    return {key: proof[key] for key in ('id', 'number', 'mode', 'confirmed_by')} | {
        'is_posted': entry.is_posted, 'is_reversed': entry.is_reversed,
        'reversal_id': str(entry.reversed_by) if entry.reversed_by else None}
