from __future__ import annotations

import csv
from decimal import Decimal
import io
import uuid

from fastapi import HTTPException
from sqlalchemy import select, text, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import TokenData
from app.models.branch import Branch
from app.models.restaurant import Brand, BrandBranch
from app.models.intake import IntakeSubmission, IntakeEvent, IntakeEvidence
from app.schemas.intake import SubmissionCreate, SubmissionAction
from app.services.company_context_service import scoped_branch_ids
from app.services.intake_policy import IntakeConflict, csv_cell, fingerprint, permitted, transition, validate_amounts


def error(code: str, status: int = 409):
    raise HTTPException(status_code=status, detail={'code': code})


def read(row: IntakeSubmission) -> dict:
    return {
        'id': str(row.id), 'company_id': str(row.company_id),
        'branch_id': str(row.branch_id) if row.branch_id else None,
        'brand_id': str(row.brand_id) if row.brand_id else None,
        'created_at': row.created_at.isoformat() if row.created_at else None,
        'submitted_by': str(row.submitted_by), 'original_text': row.original_text,
        'classification': row.classification, 'status': row.status, 'version': row.version,
    }


class IntakeService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def _scope(self, current: TokenData, branch_id, brand_id):
        allowed = await scoped_branch_ids(current, self.db)
        if allowed is not None and (branch_id is None or branch_id not in allowed):
            error('scope_denied', 403)
        # Even a branch grant does not permit reading another brand at that site.
        if current.brand_id is not None and brand_id != current.brand_id:
            error('brand_scope_denied', 403)
        if branch_id is not None:
            branch = await self.db.scalar(select(Branch.id).where(
                Branch.id == branch_id, Branch.company_id == current.company_id,
                Branch.is_active.is_(True), Branch.deleted_at.is_(None)))
            if branch is None:
                error('branch_unavailable', 404)
        if brand_id is not None:
            brand = await self.db.scalar(select(Brand.id).where(
                Brand.id == brand_id, Brand.company_id == current.company_id, Brand.is_active.is_(True)))
            if brand is None:
                error('brand_unavailable', 404)
            if branch_id is not None:
                link = await self.db.scalar(select(BrandBranch.id).where(
                    BrandBranch.company_id == current.company_id, BrandBranch.brand_id == brand_id,
                    BrandBranch.branch_id == branch_id, BrandBranch.is_active.is_(True)))
                if link is None:
                    error('brand_branch_unavailable', 404)

    def _event(self, row, actor_id, action, reason='', evidence_manifest=None, accounting_entry=None):
        snapshot = read(row)
        if evidence_manifest is not None:
            snapshot['evidence_manifest'] = evidence_manifest
        if accounting_entry is not None:
            snapshot['accounting_entry'] = accounting_entry
        self.db.add(IntakeEvent(company_id=row.company_id, submission_id=row.id, actor_id=actor_id,
                               version=row.version, action=action, reason=reason, snapshot=snapshot))

    async def _get(self, current, submission_id, *, lock=False):
        statement = select(IntakeSubmission).where(IntakeSubmission.id == submission_id,
                                                   IntakeSubmission.company_id == current.company_id)
        if lock:
            statement = statement.with_for_update()
        row = await self.db.scalar(statement)
        if row is None:
            error('submission_not_found', 404)
        await self._scope(current, row.branch_id, row.brand_id)
        if row.status == 'draft' and row.submitted_by != current.user_id:
            error('submission_not_found', 404)
        if not any(permitted(current.permissions, p) for p in ('intake.admin.review', 'intake.accounting.review')) and row.submitted_by != current.user_id:
            error('submission_not_found', 404)
        return row

    async def create(self, current: TokenData, payload: SubmissionCreate):
        if not permitted(current.permissions, 'intake.submit'):
            error('permission_denied', 403)
        await self._scope(current, payload.branch_id, payload.brand_id)
        data = payload.model_dump(mode='json')
        digest = fingerprint(data)
        # Serialize retries across workers; the unique constraint is a second guard.
        lock = int(fingerprint({'company': str(current.company_id), 'request': str(payload.request_id)})[:15], 16)
        await self.db.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': lock})
        existing = await self.db.scalar(select(IntakeSubmission).where(
            IntakeSubmission.company_id == current.company_id, IntakeSubmission.request_id == payload.request_id))
        if existing:
            if existing.payload_hash != digest or existing.submitted_by != current.user_id:
                error('idempotency_conflict')
            return read(existing)
        classification = payload.classification.model_dump(mode='json')
        duplicate_key = self._duplicate_key(classification)
        row = IntakeSubmission(id=uuid.uuid4(), company_id=current.company_id,
            branch_id=payload.branch_id, brand_id=payload.brand_id, submitted_by=current.user_id,
            request_id=payload.request_id, payload_hash=digest, duplicate_key=duplicate_key,
            original_text=payload.text, classification=classification, status='draft', version=1)
        self.db.add(row)
        # Flush the parent before its immutable event (separate ORM mappers).
        await self.db.flush()
        self._event(row, current.user_id, 'draft_created')
        await self.db.commit()
        return read(row)

    @staticmethod
    def _duplicate_key(data):
        return fingerprint({k: str(data.get(k, '')).strip().casefold() for k in
                            ('supplier_name', 'document_number', 'occurred_on')} |
                           {'total_amount': str(Decimal(str(data['total_amount'])).quantize(Decimal('0.01')))})

    async def _query(self, current):
        statement = select(IntakeSubmission).where(IntakeSubmission.company_id == current.company_id,
            or_(IntakeSubmission.status != 'draft', IntakeSubmission.submitted_by == current.user_id))
        allowed = await scoped_branch_ids(current, self.db)
        if allowed is not None:
            statement = statement.where(IntakeSubmission.branch_id.in_(allowed))
        if current.brand_id is not None:
            statement = statement.where(IntakeSubmission.brand_id == current.brand_id)
        if not any(permitted(current.permissions, p) for p in ('intake.admin.review', 'intake.accounting.review')):
            statement = statement.where(IntakeSubmission.submitted_by == current.user_id)
        return statement

    async def list(self, current, status=None, limit=50, offset=0):
        statement = await self._query(current)
        if status:
            statement = statement.where(IntakeSubmission.status == status)
        rows = (await self.db.scalars(statement.order_by(IntakeSubmission.created_at.desc(), IntakeSubmission.id).offset(offset).limit(limit))).all()
        return [read(row) for row in rows]

    def _duplicate_predicate(self, row, duplicate_key):
        hashes = select(IntakeEvidence.sha256).where(
            IntakeEvidence.company_id == row.company_id, IntakeEvidence.submission_id == row.id)
        matching_evidence = select(IntakeEvidence.submission_id).where(
            IntakeEvidence.company_id == row.company_id, IntakeEvidence.sha256.in_(hashes))
        return or_(IntakeSubmission.duplicate_key == duplicate_key,
                   IntakeSubmission.id.in_(matching_evidence))

    async def detail(self, current, submission_id):
        row = await self._get(current, submission_id)
        events = (await self.db.scalars(select(IntakeEvent).where(
            IntakeEvent.company_id == current.company_id, IntakeEvent.submission_id == row.id
        ).order_by(IntakeEvent.version))).all()
        candidates = []
        if any(permitted(current.permissions, p) for p in ('intake.admin.review', 'intake.accounting.review')):
            statement = await self._query(current)
            matches = (await self.db.scalars(statement.where(self._duplicate_predicate(row, row.duplicate_key),
                IntakeSubmission.id != row.id, IntakeSubmission.status.notin_(['draft', 'rejected', 'cancelled'])).limit(20))).all()
            candidates = [read(item) for item in matches]
        accounting_entry = None
        proof = next((e.snapshot.get('accounting_entry') for e in reversed(events)
                      if e.action == 'accounting_confirm'), None)
        if proof:
            from app.services.intake_accounting import entry_status
            accounting_entry = await entry_status(self.db, row, proof)
        from app.services.intake_payable_service import read_link
        payable = await read_link(self.db, current, row.id, row.branch_id)
        return {'submission': read(row), 'possible_duplicates': candidates, 'accounting_entry': accounting_entry, 'payable': payable,
                'events': [{'action': e.action, 'version': e.version, 'actor_id': str(e.actor_id),
                            'reason': e.reason, 'created_at': e.created_at.isoformat(), 'snapshot': e.snapshot} for e in events]}

    async def action(self, current, submission_id, payload: SubmissionAction):
        row = await self._get(current, submission_id, lock=True)
        accounting_entry = None
        if payload.posting is not None and payload.action != 'accounting_confirm':
            error('posting_not_allowed')
        if payload.action == 'accounting_confirm':
            from app.services.intake_accounting import require_posting_access
            require_posting_access(current)
            if row.status == 'accounting_confirmed':
                previous = await self.db.scalar(select(IntakeEvent).where(
                    IntakeEvent.company_id == current.company_id,
                    IntakeEvent.submission_id == row.id, IntakeEvent.version == row.version,
                    IntakeEvent.action == 'accounting_confirm'))
                proof = (previous.snapshot.get('accounting_entry') if previous else None)
                if (proof and proof.get('request_hash') == fingerprint(payload.model_dump(mode='json'))
                        and proof.get('confirmed_by') == str(current.user_id)):
                    from app.services.intake_accounting import entry_status
                    return {**read(row), 'accounting_entry': await entry_status(self.db, row, proof)}
                error('idempotency_conflict')
        try:
            after = transition(row.status, payload.action, version=row.version,
                expected_version=payload.expected_version, permissions=current.permissions,
                actor=str(current.user_id), submitter=str(row.submitted_by), reason=payload.reason)
            if payload.classification is not None and payload.action not in {'save_draft', 'submit', 'resubmit', 'admin_confirm', 'accounting_confirm'}:
                raise IntakeConflict('classification_not_allowed')
            if payload.text is not None and payload.action not in {'save_draft', 'submit', 'resubmit'}:
                raise IntakeConflict('original_text_locked')
            data = payload.classification.model_dump(mode='json') if payload.classification else dict(row.classification)
            duplicate_key = self._duplicate_key(data)
            evidence_manifest = None
            if payload.action in {'submit', 'resubmit', 'admin_confirm'}:
                validate_amounts(data)
            if payload.action in {'submit', 'resubmit'}:
                evidence_manifest = await self.evidence(current, submission_id)
                if not evidence_manifest and len(payload.reason.strip()) < 5:
                    raise IntakeConflict('evidence_or_reason_required')
            if payload.action == 'admin_confirm':
                # Detect even matches outside reviewer's scope, without disclosing them.
                duplicate = await self.db.scalar(select(IntakeSubmission.id).where(
                    IntakeSubmission.company_id == current.company_id, IntakeSubmission.id != row.id,
                    self._duplicate_predicate(row, duplicate_key),
                    IntakeSubmission.status.notin_(['draft', 'rejected', 'cancelled'])).limit(1))
                if duplicate and not payload.duplicate_resolution.strip():
                    raise IntakeConflict('duplicate_resolution_required')
            if payload.action == 'accounting_confirm':
                accounting_keys = {'account_code', 'accounting_date', 'vat_treatment', 'wht_treatment'}
                if any(data.get(k) != row.classification.get(k) for k in set(data) | set(row.classification) if k not in accounting_keys):
                    raise IntakeConflict('business_changes_require_admin_review')
                if not data.get('accounting_date'):
                    raise IntakeConflict('accounting_fields_required')
                from app.services.intake_accounting import confirm
                accounting_entry = await confirm(self.db, current, row, data, payload.posting)
                accounting_entry['request_hash'] = fingerprint(payload.model_dump(mode='json'))
        except PermissionError as exc:
            error(str(exc), 403)
        except IntakeConflict as exc:
            error(str(exc))
        if payload.text is not None:
            row.original_text = payload.text
        row.classification = data
        row.duplicate_key = duplicate_key
        row.status = after
        row.version += 1
        if payload.action == 'admin_confirm':
            row.admin_confirmed_by = current.user_id
        if payload.action == 'accounting_return':
            row.admin_confirmed_by = None
        if payload.action == 'accounting_confirm':
            row.accounting_confirmed_by = current.user_id
        reason = payload.reason
        if payload.duplicate_resolution:
            reason += '\nDuplicate review: ' + payload.duplicate_resolution
        self._event(row, current.user_id, payload.action, reason, evidence_manifest, accounting_entry)
        await self.db.commit()
        return read(row)

    async def add_evidence(self, current, submission_id, request_id, content: bytes):
        from hashlib import sha256
        from app.models.intake import IntakeEvidence
        row = await self._get(current, submission_id, lock=True)
        if not permitted(current.permissions, 'intake.submit') or row.submitted_by != current.user_id:
            error('submitter_only', 403)
        digest = sha256(content).hexdigest()
        previous = await self.db.scalar(select(IntakeEvidence).where(
            IntakeEvidence.company_id == current.company_id, IntakeEvidence.submission_id == row.id,
            IntakeEvidence.request_id == request_id))
        if previous:
            if previous.sha256 != digest:
                error('idempotency_conflict')
            return {'id': str(previous.id), 'version': row.version}
        if row.status not in {'draft', 'submitter_action'}:
            error('evidence_locked')
        if not content or len(content) > 5 * 1024 * 1024:
            error('evidence_size_limit', 413)
        if content.startswith(b'\x89PNG\r\n\x1a\n'):
            media = 'image/png'
        elif content.startswith(b'\xff\xd8\xff'):
            media = 'image/jpeg'
        else:
            error('png_or_jpeg_required', 415)
        existing = (await self.db.scalars(select(IntakeEvidence.sha256).where(
            IntakeEvidence.company_id == current.company_id, IntakeEvidence.submission_id == row.id))).all()
        if digest in existing:
            error('evidence_already_attached')
        if len(existing) >= 10:
            error('evidence_count_limit')
        evidence = IntakeEvidence(id=uuid.uuid4(), company_id=current.company_id, submission_id=row.id,
            request_id=request_id, uploaded_by=current.user_id, sha256=digest, media_type=media, content=content)
        self.db.add(evidence)
        row.version += 1
        self._event(row, current.user_id, 'evidence_added', str(evidence.id))
        await self.db.commit()
        return {'id': str(evidence.id), 'version': row.version}

    async def evidence(self, current, submission_id, evidence_id=None):
        from app.models.intake import IntakeEvidence
        row = await self._get(current, submission_id)
        statement = select(IntakeEvidence).where(IntakeEvidence.company_id == current.company_id,
                                                IntakeEvidence.submission_id == row.id)
        if evidence_id:
            result = await self.db.scalar(statement.where(IntakeEvidence.id == evidence_id))
            if result is None:
                error('evidence_not_found', 404)
            return result
        rows = (await self.db.execute(select(IntakeEvidence.id, IntakeEvidence.media_type, IntakeEvidence.sha256).where(
            IntakeEvidence.company_id == current.company_id, IntakeEvidence.submission_id == row.id
        ).order_by(IntakeEvidence.created_at))).all()
        return [{'id': str(e.id), 'media_type': e.media_type, 'sha256': e.sha256} for e in rows]

    async def export(self, current, payload):
        from app.models.intake import IntakeExport
        if not permitted(current.permissions, 'intake.accounting.review'):
            error('permission_denied', 403)
        ids = [item.id for item in payload.items]
        if len(set(ids)) != len(ids):
            error('duplicate_export_selection')
        digest = fingerprint(payload.model_dump(mode='json'))
        lock = int(fingerprint({'export': str(payload.request_id), 'company': str(current.company_id)})[:15], 16)
        await self.db.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': lock})
        previous = await self.db.scalar(select(IntakeExport).where(
            IntakeExport.company_id == current.company_id, IntakeExport.request_id == payload.request_id))
        if previous:
            if previous.created_by != current.user_id or previous.payload_hash != digest:
                error('idempotency_conflict')
            # Re-check live scopes; an old export must not bypass revoked branch access.
            for item in previous.snapshots:
                await self._get(current, uuid.UUID(item['id']))
            return previous.id, previous.content
        snapshots = []
        # Stable ordering avoids deadlocks between overlapping export batches.
        for item in sorted(payload.items, key=lambda item: str(item.id)):
            row = await self._get(current, item.id, lock=True)
            if row.status != 'accounting_confirmed' or row.version != item.expected_version:
                error('export_requires_current_confirmed_revision')
            snapshots.append(read(row))
        columns = ['submission_id', 'company_id', 'branch_id', 'brand_id', 'version', 'original_text',
            'description', 'category', 'occurred_on', 'supplier_name', 'document_number', 'subtotal',
            'vat_amount', 'total_amount', 'payment_status', 'account_code', 'accounting_date', 'vat_treatment', 'wht_treatment']
        stream = io.StringIO(newline='')
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for item in snapshots:
            values = {**item['classification'], **{k: item[k] for k in
                      ('company_id', 'branch_id', 'brand_id', 'version', 'original_text')}}
            values['submission_id'] = item['id']
            writer.writerow({k: csv_cell(values.get(k)) for k in columns})
        batch = IntakeExport(id=uuid.uuid4(), company_id=current.company_id, request_id=payload.request_id,
            created_by=current.user_id, payload_hash=digest, content=stream.getvalue(), snapshots=snapshots)
        self.db.add(batch)
        await self.db.commit()
        return batch.id, batch.content

    async def export_history(self, current):
        from app.models.intake import IntakeExport
        if not permitted(current.permissions, 'intake.accounting.review'):
            error('permission_denied', 403)
        allowed = await scoped_branch_ids(current, self.db)
        batches = (await self.db.scalars(select(IntakeExport).where(
            IntakeExport.company_id == current.company_id,
            IntakeExport.created_by == current.user_id
        ).order_by(IntakeExport.created_at.desc()).limit(20))).all()
        result = []
        for batch in batches:
            if any((allowed is not None and (item['branch_id'] is None or uuid.UUID(item['branch_id']) not in allowed)) or
                   (current.brand_id is not None and item['brand_id'] != str(current.brand_id))
                   for item in batch.snapshots):
                continue
            result.append({'id': str(batch.id), 'created_at': batch.created_at.isoformat(),
                           'item_count': len(batch.snapshots), 'status': 'export_snapshot'})
        return result

    async def download_export(self, current, export_id):
        from app.models.intake import IntakeExport
        if not permitted(current.permissions, 'intake.accounting.review'):
            error('permission_denied', 403)
        batch = await self.db.scalar(select(IntakeExport).where(
            IntakeExport.id == export_id, IntakeExport.company_id == current.company_id,
            IntakeExport.created_by == current.user_id))
        if batch is None:
            error('export_not_found', 404)
        for snapshot in batch.snapshots:
            await self._get(current, uuid.UUID(snapshot['id']))
        return batch.content
