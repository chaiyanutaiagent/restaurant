"""Actual native handlers/selector/middleware; physical boundary is isolated fixture.

No auth override, synthetic TokenData, mocked financial result or production URL.
"""
import os
from types import SimpleNamespace
from fastapi import FastAPI
from sqlalchemy import text
from app.main import app as normal
from app.sketchbiz_runtime import native_route_allowed
from app.routers import auth, intake, payable, cost_analysis, tax_operations
from app.database import AsyncSessionLocal
from app.capabilities_v1.middleware import HierarchicalCapabilityMiddleware
from app.sketchbiz_product.activation_configuration import FIXED
from activation import COMPANY

app = FastAPI()
app.exception_handlers.update(normal.exception_handlers)
for module in (auth, intake, payable, cost_analysis, tax_operations):
    app.router.routes.extend(route for route in module.router.routes if native_route_allowed(route))
app.state.sketchbiz_presentation_identities = {
    kind: SimpleNamespace(kind=kind, brand_id=value[0], branch_id=value[1], business_type=value[2], target_database=value[2])
    for kind, value in FIXED.items()
}

async def isolated_identity(db):
    identity = (await db.execute(text('SELECT current_database(), current_user, (SELECT system_identifier::text FROM pg_control_system())'))).one()
    if tuple(identity) != ('sketchbiz_erp_db', 'fcs_sketchbiz_ops', os.environ['EXPENSE_TEST_SYSTEM']):
        raise RuntimeError('Isolated fixture database identity mismatch')

async def unused_readiness(scope):
    raise AssertionError('New expense routes must not impersonate another capability readiness')

binding = SimpleNamespace(company_id=str(COMPANY), key='isolated-expense-' + os.environ['EXPENSE_TEST_NONCE'])
app.add_middleware(HierarchicalCapabilityMiddleware, enabled=True, binding=binding,
    session_factory=AsyncSessionLocal, ops_factory=AsyncSessionLocal,
    readiness=unused_readiness, verify_identity=isolated_identity)
