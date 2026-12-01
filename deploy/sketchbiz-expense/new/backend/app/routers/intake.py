"""ERP inbox: explicit accounting confirmation may post a journal, never a payment or stock move."""
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.dependencies import TokenData, require_any_permission
from app.schemas.intake import ExportCreate, SubmissionAction, SubmissionCreate
from app.services.intake_service import IntakeService


def enabled():
    if not settings.intake_enabled:
        raise HTTPException(status_code=404, detail='Intake is not enabled')


router = APIRouter(prefix='/api/v1/company/intake', tags=['company-intake'], dependencies=[Depends(enabled)])
access = require_any_permission('intake.submit', 'intake.admin.review', 'intake.accounting.review')


def ok(data):
    return {'data': data, 'error': None}


@router.get('')
async def list_submissions(response: Response, state: str | None = Query(default=None, max_length=30),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=1000000),
    current: TokenData = Depends(access), db: AsyncSession = Depends(get_db)):
    response.headers['Cache-Control'] = 'private, no-store'
    return ok(await IntakeService(db).list(current, state, limit, offset))


@router.post('')
async def create_submission(payload: SubmissionCreate, response: Response,
    current: TokenData = Depends(access), db: AsyncSession = Depends(get_db)):
    response.headers['Cache-Control'] = 'private, no-store'
    return ok(await IntakeService(db).create(current, payload))


@router.post('/exports')
async def export_submissions(payload: ExportCreate,
    current: TokenData = Depends(access), db: AsyncSession = Depends(get_db)):
    batch_id, content = await IntakeService(db).export(current, payload)
    return Response(content='\ufeff' + content, media_type='text/csv; charset=utf-8', headers={
        'Cache-Control': 'private, no-store', 'X-Intake-Export-ID': str(batch_id),
        'Content-Disposition': f'attachment; filename="intake-{batch_id}.csv"'})


@router.get('/exports/history')
async def export_history(response: Response, current: TokenData = Depends(access),
    db: AsyncSession = Depends(get_db)):
    response.headers['Cache-Control'] = 'private, no-store'
    return ok(await IntakeService(db).export_history(current))


@router.get('/exports/{export_id}')
async def download_export(export_id: uuid.UUID, current: TokenData = Depends(access),
    db: AsyncSession = Depends(get_db)):
    content = await IntakeService(db).download_export(current, export_id)
    return Response(content='\ufeff' + content, media_type='text/csv; charset=utf-8', headers={
        'Cache-Control': 'private, no-store',
        'Content-Disposition': f'attachment; filename="intake-{export_id}.csv"'})


@router.get('/{submission_id}')
async def submission_detail(submission_id: uuid.UUID, response: Response,
    current: TokenData = Depends(access), db: AsyncSession = Depends(get_db)):
    response.headers['Cache-Control'] = 'private, no-store'
    return ok(await IntakeService(db).detail(current, submission_id))


@router.post('/{submission_id}/actions')
async def submission_action(submission_id: uuid.UUID, payload: SubmissionAction, response: Response,
    current: TokenData = Depends(access), db: AsyncSession = Depends(get_db)):
    response.headers['Cache-Control'] = 'private, no-store'
    return ok(await IntakeService(db).action(current, submission_id, payload))


@router.post('/{submission_id}/evidence')
async def upload_evidence(submission_id: uuid.UUID, request_id: uuid.UUID, response: Response,
    file: UploadFile = File(...), current: TokenData = Depends(access),
    db: AsyncSession = Depends(get_db)):
    response.headers['Cache-Control'] = 'private, no-store'
    content = await file.read(5 * 1024 * 1024 + 1)
    return ok(await IntakeService(db).add_evidence(current, submission_id, request_id, content))


@router.get('/{submission_id}/evidence')
async def list_evidence(submission_id: uuid.UUID, response: Response,
    current: TokenData = Depends(access), db: AsyncSession = Depends(get_db)):
    response.headers['Cache-Control'] = 'private, no-store'
    return ok(await IntakeService(db).evidence(current, submission_id))


@router.get('/{submission_id}/evidence/{evidence_id}')
async def download_evidence(submission_id: uuid.UUID, evidence_id: uuid.UUID,
    current: TokenData = Depends(access), db: AsyncSession = Depends(get_db)):
    item = await IntakeService(db).evidence(current, submission_id, evidence_id)
    extension = 'png' if item.media_type == 'image/png' else 'jpg'
    return Response(content=item.content, media_type=item.media_type, headers={
        'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff',
        'Content-Disposition': f'attachment; filename="{item.id}.{extension}"'})
