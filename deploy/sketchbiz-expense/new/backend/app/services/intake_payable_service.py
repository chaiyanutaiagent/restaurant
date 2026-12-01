"""Attach an AP invoice to an existing expense journal; never repost its cost."""
from datetime import date
from decimal import Decimal
import hashlib
import json

from fastapi import HTTPException
from sqlalchemy import select, func
from app.models.intake import IntakeEvent
from app.models.payable import SupplierInvoice, APPaymentAllocation
from app.models.tax_settings import BranchTaxProfile, CompanyTaxProfile
from app.services.accounting_service import AccountingService, q2
from app.services.document_lifecycle_service import document_lock
from app.services.intake_service import IntakeService
from app.services.tax_operations_service import TaxOperationsService
from app.schemas.tax_operations import TaxLedgerIngest


def reject(message):
    raise HTTPException(409, detail=message)


async def prepare_link(db, current, data, supplier):
    if current is None or not {'intake.accounting.review', 'accounting.payment.create'}.issubset(set(current.permissions)) and '*' not in current.permissions:
        raise HTTPException(403, detail='ต้องมีสิทธิ์ตรวจบัญชี Intake และสร้างเจ้าหนี้เดิม')
    from app.config import settings
    if not settings.intake_enabled:
        raise HTTPException(404, detail='Intake is not enabled')
    if current.company_id != supplier.company_id:
        raise HTTPException(403, detail='Company scope mismatch')
    if data.po_id:
        reject('รายการรายจ่ายอ้างอิง Intake ต้องไม่ผูก PO ซ้ำ')
    await document_lock(db, current.company_id, 'accounting', 'posting')
    row = await IntakeService(db)._get(current, data.intake_submission_id, lock=True)
    if row.branch_id != data.branch_id or row.status != 'accounting_confirmed' or row.classification['category'] != 'expense':
        reject('ต้องเป็นรายจ่ายที่บัญชียืนยันแล้วในสาขาเดียวกัน')
    if row.submitted_by == current.user_id:
        raise HTTPException(403, detail='ผู้ส่งไม่สามารถเชื่อมบัญชีรายจ่ายของตนเอง')
    if not row.classification.get('supplier_name') or row.classification['supplier_name'].strip().casefold() != supplier.name.strip().casefold():
        reject('ผู้ขายที่เลือกต้องตรงกับชื่อคู่ค้าที่แอดมินอนุมัติไว้ในรายจ่าย')
    normalized = data.model_dump(mode='json')
    normalized.pop('idempotency_key', None)  # Transport retry key is not the source's financial identity.
    for field in ('subtotal', 'vat_amount', 'wht_amount'):
        normalized[field] = str(q2(getattr(data, field)))
    fingerprint = hashlib.sha256(json.dumps(normalized, sort_keys=True).encode()).hexdigest()
    existing = await db.scalar(select(SupplierInvoice).where(SupplierInvoice.company_id == current.company_id,
        SupplierInvoice.intake_submission_id == row.id))
    if existing is not None:
        if existing.source_link_hash != fingerprint:
            reject('รายการ Intake นี้เชื่อมเจ้าหนี้แล้ว แต่ข้อมูลคำขอต่างจากเดิม')
        return row, None, fingerprint, existing
    event = await db.scalar(select(IntakeEvent).where(IntakeEvent.company_id == current.company_id,
        IntakeEvent.submission_id == row.id, IntakeEvent.action == 'accounting_confirm').order_by(IntakeEvent.version.desc()))
    proof = event.snapshot.get('accounting_entry') if event else None
    if not proof or proof.get('mode') != 'posted':
        reject('ต้องใช้สมุดรายวันจากรายจ่าย Intake นี้ ไม่สร้างเจ้าหนี้ซ้ำจากเอกสารอ้างอิง')
    import uuid
    entry = await AccountingService(db).get_entry(uuid.UUID(proof['id']), current.company_id)
    if (entry.branch_id != row.branch_id or not entry.is_posted or entry.is_reversed
            or entry.reference_type != 'IntakeSubmission' or entry.reference_id != str(row.id)):
        reject('สมุดรายวันต้นทางไม่พร้อม หรือถูกกลับรายการแล้ว')
    c = row.classification
    if c.get('payment_status') != 'unpaid':
        reject('ต้นทางระบุว่าจ่ายแล้วหรือจ่ายบางส่วน ต้องกระทบยอดเดิมก่อน ไม่สร้างเจ้าหนี้หรือจ่ายซ้ำ')
    if (q2(data.subtotal) != q2(c['subtotal']) or q2(data.vat_amount) != q2(c['vat_amount'])
            or data.invoice_date != date.fromisoformat(c['occurred_on'])):
        reject('ยอดและวันที่ใบแจ้งหนี้ต้องตรงกับรายจ่ายที่อนุมัติไว้')
    gross = q2(data.subtotal + data.vat_amount)
    vat = q2(data.vat_amount) if data.input_vat_claimable else Decimal('0.00')
    expense = gross - vat
    debits = Decimal('0'); tax = Decimal('0'); ap = Decimal('0')
    for line in entry.lines:
        debit, credit, account = q2(line.debit_amount), q2(line.credit_amount), line.account
        if not account.is_active or account.is_header:
            reject('บัญชีต้นทางถูกปิดใช้ ต้องให้บัญชีตรวจทาน')
        if credit:
            if account.code != '2101' or debit:
                reject('ต้นทางมีการจ่าย/หักภาษีหรือไม่ใช่เจ้าหนี้2101 ไม่แปลงหรือจ่ายซ้ำ')
            ap += credit
        elif account.code == '1104':
            tax += debit
        elif account.account_type == 'expense':
            debits += debit
        else:
            reject('ต้นทางต้องเป็นรายจ่าย ไม่ใช่สต๊อกหรือสินทรัพย์อื่น')
    if (debits, tax, ap) != (expense, vat, gross):
        reject('คู่บัญชีรายจ่าย ภาษีซื้อ และเจ้าหนี้ต้นทางไม่ตรงกับเอกสาร')
    if data.input_vat_claimable and data.vat_amount > 0:
        profile = await db.scalar(select(CompanyTaxProfile).where(CompanyTaxProfile.company_id == current.company_id))
        branch = await db.scalar(select(BranchTaxProfile).where(BranchTaxProfile.company_id == current.company_id,
            BranchTaxProfile.branch_id == data.branch_id))
        if (not data.tax_invoice_number or not data.tax_invoice_date or not supplier.tax_id or not supplier.branch_code
                or profile is None or not profile.vat_registered or not profile.tax_id or branch is None
                or len(supplier.tax_id) != 13 or not supplier.tax_id.isdigit()
                or len(supplier.branch_code) != 5 or not supplier.branch_code.isdigit()):
            reject('ภาษีซื้อที่ใช้สิทธิ์ต้องมีใบกำกับ วันที่ เลขภาษี/สาขาผู้ขาย และทะเบียนภาษีบริษัท/สาขา')
    await TaxOperationsService(db)._ensure_period_mutable(current.company_id, data.tax_invoice_date or data.invoice_date, data.branch_id, serialize_intake=True)
    return row, entry, fingerprint, None


async def capture_input_tax(db, invoice, supplier, actor_id):
    # Same source key as TaxOperationsService.sync_legacy: sync cannot duplicate it.
    tax = TaxOperationsService(db)
    await tax._ensure_period_mutable(invoice.company_id, invoice.tax_invoice_date or invoice.invoice_date, invoice.branch_id, serialize_intake=True)
    await tax._upsert_without_commit(invoice.company_id, actor_id, TaxLedgerIngest(
        source_module='purchasing', tax_direction='input', tax_category='standard' if invoice.vat_amount else 'zero',
        source_document_type='supplier_invoice', source_document_id=str(invoice.id), source_status=invoice.status,
        document_number=invoice.tax_invoice_number or invoice.supplier_ref or invoice.invoice_number,
        document_date=invoice.tax_invoice_date or invoice.invoice_date, branch_id=invoice.branch_id,
        counterparty_name=supplier.name, counterparty_tax_id=supplier.tax_id, counterparty_branch_code=supplier.branch_code,
        base_amount=invoice.subtotal, tax_amount=invoice.vat_amount, total_amount=invoice.total_amount,
        vat_rate=q2(invoice.vat_amount / invoice.subtotal * 100) if invoice.subtotal else Decimal('0'),
        status='posted' if invoice.input_vat_claimable else 'excluded', source_event_at=invoice.updated_at))


async def read_link(db, current, source_id, branch_id):
    if '*' not in current.permissions and 'accounting.payment.view' not in current.permissions:
        return None
    invoice = await db.scalar(select(SupplierInvoice).where(SupplierInvoice.company_id == current.company_id,
        SupplierInvoice.branch_id == branch_id, SupplierInvoice.intake_submission_id == source_id))
    if invoice is None:
        return None
    allocated, wht = (await db.execute(select(func.coalesce(func.sum(APPaymentAllocation.allocated_amount), 0),
        func.coalesce(func.sum(APPaymentAllocation.wht_amount), 0)).where(APPaymentAllocation.company_id == current.company_id,
        APPaymentAllocation.invoice_id == invoice.id))).one()
    return {'id': str(invoice.id), 'number': invoice.invoice_number, 'status': invoice.status,
        'total_amount': str(invoice.total_amount), 'allocated_amount': str(q2(allocated)),
        'wht_amount': str(q2(wht)), 'net_paid': str(q2(allocated - wht)), 'remaining_amount': str(invoice.remaining_amount)}
