"""New target composition only; no payment or old financial lifecycle."""
import asyncio
import hashlib
import json
from pathlib import Path
import types
import sys
import uuid
import httpx
from sqlalchemy import text, update
from app.models.platform import PlatformTenantProfile
from app.database import AsyncSessionLocal
from app.schemas.payable import SupplierInvoiceCreate
from app.services.payable_service import PayableService
from app.sketchbiz_product.activation_configuration import FIXED
from activation import COMPANY

E = Path('/evidence')
fixture = json.loads((E / 'fixture-private.json').read_text())
result = {'groups': [], 'requests': [], 'setup': ['Native password logins are setup, not repeated login assertions'],
    'old_suites_rerun': False, 'payments_executed': False, 'production': False}

def record(group):
    result['groups'].append(group)
    (E / 'http-result.json').write_text(json.dumps(result, indent=2))

async def call(client, method, path, expected=200, **kwargs):
    response = await client.request(method, '/api/v1' + path, **kwargs)
    result['requests'].append({'method': method, 'path': path, 'status': response.status_code})
    assert response.status_code == expected, (method, path, response.status_code, response.text[:1200])
    return response.json()

async def main():
    clients = {}
    for role, user in fixture['users'].items():
        for kind, value in FIXED.items():
            client = httpx.AsyncClient(base_url='http://127.0.0.1:8000', timeout=30)
            response = await client.post('/api/v1/auth/login', json={'company_id': str(COMPANY),
                'branch_id': value[1], 'username': user['username'], 'password': user['password']})
            response.raise_for_status()
            client.headers['Authorization'] = 'Bearer ' + response.json()['data']['access_token']
            clients[role, kind] = client
    for kind, value in FIXED.items():
        owner = clients['owner', kind]
        await call(owner, 'GET', '/company/intake')
        response = await call(owner, 'GET', '/tax-operations/dashboard?year=2026&month=12')
        assert response['data']['branch_id'] == value[1]
        await call(owner, 'GET', '/company/cost-analysis?start=2026-12-01&end=2026-12-01')
        other = next(item[1] for item in FIXED.values() if item[1] != value[1])
        await call(owner, 'GET', '/tax-operations/dashboard?year=2026&month=12&branch_id=' + other, 403)
    record('Actual target route selector/middleware native authenticated 3-scope read binding; explicit other branch denied')
    body = dict(idempotency_key=str(uuid.uuid4()), intake_submission_id=fixture['source_id'],
        supplier_id=fixture['supplier_id'], branch_id=FIXED['retail'][1], supplier_ref='SYNTH-EXPENSE',
        invoice_date='2026-12-01', subtotal='1000.00', vat_amount='0.00', wht_amount=0,
        input_vat_claimable=False, nonclaimable_reason='Synthetic source without VAT')
    # Native pre-Intake request hashing, without creating an old invoice scenario.
    old = types.ModuleType('old_live_payable_schema')
    sys.modules[old.__name__] = old
    exec(compile(Path('/baseline/app/schemas/payable.py').read_text(), 'exact_live_payable_schema.py', 'exec'), old.__dict__)
    legacy_payload = {k: v for k, v in body.items() if k != 'intake_submission_id'}
    old_data = old.SupplierInvoiceCreate(**legacy_payload)
    expected_hash = hashlib.sha256(json.dumps(old_data.model_dump(mode='json'), sort_keys=True).encode()).hexdigest()
    async with AsyncSessionLocal() as db:
        fingerprint, replay = await PayableService(db)._invoice_request(COMPANY, uuid.UUID(fixture['users']['owner']['id']), SupplierInvoiceCreate(**legacy_payload))
        assert fingerprint == expected_hash and replay is None
        await db.rollback()
    record('New nullable source field does not change the exact pre-Intake invoice request fingerprint')
    # Newly approved submit-only maker cannot use the new source/AP composition.
    await call(clients['checker', 'retail'], 'POST', '/payable/invoices', 403, json=body)
    async with AsyncSessionLocal() as db:
        journals = await db.scalar(text('SELECT count(*) FROM journal_entries'))
    first = await call(clients['owner', 'retail'], 'POST', '/payable/invoices', 201, json=body)
    second_body = {**body, 'idempotency_key': str(uuid.uuid4())}
    second = await call(clients['owner', 'retail'], 'POST', '/payable/invoices', 201, json=second_body)
    assert first['data']['id'] == second['data']['id']
    async with AsyncSessionLocal() as db:
        assert await db.scalar(text('SELECT count(*) FROM supplier_invoices')) == 1
        assert await db.scalar(text('SELECT count(*) FROM journal_entries')) == journals
        receipts = await db.scalar(text("SELECT count(*) FROM audit_logs WHERE action='accounting.invoice.request'"))
        assert receipts == 2
        assert await db.scalar(text('SELECT count(*) FROM ap_payments')) == 0
    record('New Intake identity/native transport key composition: one AP, two request receipts, no journal repost or payment; maker denied')
    async with AsyncSessionLocal() as db:
        await db.execute(text("UPDATE platform_tenant_profiles SET feature_flags='{}' WHERE company_id=:company"), {'company': COMPANY})
        await db.commit()
    denied = await call(clients['owner', 'retail'], 'GET', '/company/intake', 403)
    assert denied['detail']['code'] == 'expense_erp_not_enabled'
    record('New target expense routing retains ERP-disabled denial')
    # Leave ERP enabled for read-only visual review; no validation replay.
    async with AsyncSessionLocal() as db:
        await db.execute(update(PlatformTenantProfile).where(PlatformTenantProfile.company_id == COMPANY).values(feature_flags={'erp': True}))
        await db.commit()
    for client in clients.values():
        await client.aclose()
    result['status'] = 'PASS'
    (E / 'http-result.json').write_text(json.dumps(result, indent=2))
    print('PASS new target composition only; no payment/old lifecycle')

if __name__ == '__main__':
    try:
        asyncio.run(main())
    except BaseException:
        result['status'] = 'FAIL'
        result['failure'] = __import__('traceback').format_exc()
        (E / 'http-result.json').write_text(json.dumps(result, indent=2))
        raise
