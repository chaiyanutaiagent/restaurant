"""Pure intake workflow rules. No accounting or stock writes occur here."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json


class IntakeConflict(ValueError):
    pass


@dataclass(frozen=True)
class Transition:
    action: str
    before: str
    after: str
    permission: str
    reason_required: bool = False


TRANSITIONS = (
    Transition('save_draft', 'draft', 'draft', 'intake.submit'),
    Transition('save_draft', 'submitter_action', 'submitter_action', 'intake.submit'),
    Transition('submit', 'draft', 'admin_pending', 'intake.submit'),
    Transition('cancel', 'draft', 'cancelled', 'intake.submit'),
    Transition('admin_confirm', 'admin_pending', 'accounting_pending', 'intake.admin.review'),
    Transition('admin_return', 'admin_pending', 'submitter_action', 'intake.admin.review', True),
    Transition('reject', 'admin_pending', 'rejected', 'intake.admin.review', True),
    Transition('resubmit', 'submitter_action', 'admin_pending', 'intake.submit'),
    Transition('cancel', 'admin_pending', 'cancelled', 'intake.submit'),
    Transition('cancel', 'submitter_action', 'cancelled', 'intake.submit'),
    Transition('accounting_return', 'accounting_pending', 'admin_pending', 'intake.accounting.review', True),
    Transition('accounting_confirm', 'accounting_pending', 'accounting_confirmed', 'intake.accounting.review'),
)


def permitted(permissions: list[str], permission: str) -> bool:
    return '*' in permissions or permission in permissions


def transition(status: str, action: str, *, version: int, expected_version: int,
               permissions: list[str], actor: str, submitter: str, reason: str = '') -> str:
    if version != expected_version:
        raise IntakeConflict('stale_version')
    rule = next((r for r in TRANSITIONS if r.before == status and r.action == action), None)
    if rule is None:
        raise IntakeConflict('invalid_transition')
    if not permitted(permissions, rule.permission):
        raise PermissionError('permission_denied')
    if action in {'cancel', 'resubmit', 'submit', 'save_draft'} and actor != submitter:
        raise PermissionError('submitter_only')
    if action in {'admin_confirm', 'accounting_confirm'} and actor == submitter:
        raise IntakeConflict('maker_checker_conflict')
    if rule.reason_required and not reason.strip():
        raise IntakeConflict('reason_required')
    return rule.after


def validate_classification(data: dict) -> None:
    """Accounting confirms an explicit human classification, never an AI verdict."""
    for key in ('account_code', 'accounting_date', 'vat_treatment', 'wht_treatment'):
        if not data.get(key) or data[key] == 'pending':
            raise IntakeConflict('accounting_fields_required')
    validate_amounts(data)


def validate_amounts(data: dict) -> None:
    """Business approval must preserve the same amount invariant as accounting."""
    try:
        subtotal = Decimal(str(data['subtotal']))
        vat = Decimal(str(data['vat_amount']))
        total = Decimal(str(data['total_amount']))
        if not all(x.is_finite() and x >= 0 and x.as_tuple().exponent >= -2 for x in (subtotal, vat, total)):
            raise IntakeConflict('invalid_amount')
        if subtotal + vat != total:
            raise IntakeConflict('amount_mismatch')
    except IntakeConflict:
        raise
    except (KeyError, InvalidOperation, TypeError, ValueError) as exc:
        raise IntakeConflict('invalid_amount') from exc


def fingerprint(payload: dict) -> str:
    return sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def csv_cell(value: object) -> str:
    """Keep free text from becoming a formula in spreadsheet programs."""
    text = '' if value is None else str(value)
    return "'" + text if text.lstrip().startswith(('=', '+', '-', '@')) or text.startswith(('\t', '\r', '\n')) else text
