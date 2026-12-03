"""Thin entry/profile view over the canonical Company and existing workspace."""
from datetime import datetime, timezone
from fastapi import HTTPException
from sqlalchemy import select
from app.models.company import Company
from app.models.audit import AuditLog
from app.models.platform_lifecycle import PlatformCustomerWorkspace
from app.services.company_brand_service import company_authority
from app.services.enrollment_setup_access import setup_access_state

PROFILE_FIELDS = ('name','name_en','address','address_en','email','phone')


async def company_profile(db, current, *, lock=False):
    query=select(Company).where(Company.id==current.company_id,Company.is_active.is_(True))
    if lock: query=query.with_for_update().execution_options(populate_existing=True)
    row=await db.scalar(query)
    if row is None: raise HTTPException(404,'Company not found')
    workspace=await db.scalar(select(PlatformCustomerWorkspace).where(PlatformCustomerWorkspace.company_id==current.company_id))
    return row, workspace


def profile_read(company, workspace):
    return {'company_id':company.id,'updated_at':company.updated_at,
        **{key:getattr(company,key) for key in PROFILE_FIELDS},
        'line_id':(workspace.contact or {}).get('line_id') if workspace else None}


async def update_profile(db,current,payload,request):
    if not company_authority(current): raise HTTPException(403,'Company scope is required')
    company,workspace=await company_profile(db,current,lock=True)
    if company.updated_at!=payload.expected_updated_at: raise HTTPException(409,'Company details changed; reload before saving')
    changes=payload.model_dump(exclude_unset=True,exclude={'expected_updated_at'})
    before=profile_read(company,workspace)
    for key in PROFILE_FIELDS:
        if key in changes:setattr(company,key,changes[key])
    if 'line_id' in changes:
        if workspace is None and changes['line_id']:
            raise HTTPException(409,'Contact workspace is not configured')
        if workspace:
            workspace.contact={**(workspace.contact or {}),'line_id':changes['line_id']}
            workspace.version+=1
    company.updated_at=datetime.now(timezone.utc)
    after=profile_read(company,workspace)
    # Same identity transaction as the mutation, server-derived actor/tenant.
    db.add(AuditLog(company_id=current.company_id,user_id=current.user_id,
        action='company.profile.updated',resource='Company',resource_id=str(company.id),
        old_value={key:before[key] for key in changes},new_value={key:after[key] for key in changes},
        ip_address=request.client.host if request.client else None,user_agent=request.headers.get('user-agent')))
    try:
        await db.commit()
        await db.refresh(company)
    except BaseException:
        await db.rollback()
        raise
    return profile_read(company,workspace)


async def entry_read(db,current):
    from app.models.user import User
    from app.middleware.tenant_host import TENANT_HOSTS
    company,_=await company_profile(db,current)
    user=await db.get(User,current.user_id)
    state=await setup_access_state(db,user)
    if state=='blocked':raise HTTPException(403,'Enrollment no longer authorizes access')
    hosts=sorted(host for host,tenant in TENANT_HOSTS.items() if tenant[0]==str(company.id))
    from app.services.company_module_access_service import CompanyModuleAccessService
    modules=await CompanyModuleAccessService(db).list_for_company(current.company_id,permissions=current.permissions)
    kitchen=next((row for row in modules if row.module_key=='central_kitchen'),None)
    erp=next((row for row in modules if row.module_key=='erp'),None)
    permissions=set(current.permissions)
    can=lambda *codes:'*' in permissions or bool(permissions.intersection(codes))
    return {'company_id':company.id,'company_name':company.name,'setup_only':state=='setup',
        'primary_domain':hosts[0] if len(hosts)==1 else None,
        'menus':[
            {'key':'company','label':'ข้อมูลบริษัท','route':'/company/profile','available':can('system.company.view','system.company.edit')},
            {'key':'pos','label':'POS','route':'/company/organization?tab=brands&mode=pos','available':can('system.branch.view')},
            *([{'key':'erp','label':'ERP · เลือกร้าน','route':'/branches','available':state!='setup' and bool(erp and erp.effective_access) and can('system.branch.view')},
               {'key':'hr','label':'ฝ่ายบุคคล / HR','route':'/hr','available':state!='setup' and bool(erp and erp.effective_access) and can('hr.employee.view')}]
              if str(company.id)=='1b8a1818-44d6-4d5f-9d22-e5e17b23c081' else []),
            {'key':'kitchen','label':'ครัวกลาง','route':'/company-kitchen','available':state!='setup' and bool(kitchen and kitchen.effective_access) and can('company.kitchen.view','company.kitchen.manage','system.company.edit')},
        ]}
