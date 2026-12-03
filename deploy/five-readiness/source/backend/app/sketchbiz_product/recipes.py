"""Create new native recipe versions; never patch historical recipe rows."""
from decimal import Decimal
from types import SimpleNamespace
from sqlalchemy import select,func,text,or_
from app.models.restaurant import Recipe
from app.models.product import Product
from app.models.takeaway import TakeawayRecipe,TakeawayCatalogItem,TakeawayRecipeIngredient
from app.schemas.restaurant import RecipeCreate,RecipeRead
from app.schemas.takeaway import TakeawayRecipeCreate,TakeawayRecipeIngredientCreate
from pydantic import Field,model_serializer
from uuid import UUID
from .contracts import Command
from .context import fail
from .commands import execute,record
from .unit_of_work import read_transaction,transaction
from .pos import products

class RecipeVersion(Command):
    data:RecipeCreate
    source_key:str|None=Field(default=None,min_length=1,max_length=1000)
    actor_id:UUID|None=None

    @model_serializer(mode='wrap')
    def legacy_shape(self,handler):
        result=handler(self)
        for key in ('source_key','actor_id'):
            if getattr(self,key) is None:result.pop(key,None)
        return result

from app.services.recipe_service import RecipeService
class CandidateRecipeService(RecipeService):
    async def ensure_recipe_inventory_items(self,recipe,company_id,ingredient_ids,actor_id=None):
        # The legacy helper also provisions balances/replenishment policies in
        # every brand branch. A recipe edit must not perform that setup implicitly.
        rows=(await self.db.scalars(select(Product).where(Product.company_id==company_id,
            Product.brand_id==recipe.brand_id,Product.id.in_({recipe.product_id,*ingredient_ids}),
            Product.deleted_at.is_(None),Product.is_active.is_(True)))).all()
        by_id={p.id:p for p in rows}
        if set(by_id)!={recipe.product_id,*ingredient_ids}:fail('recipe_product_configuration_missing','Configure the exact brand products before creating the recipe',422)
        for id in ingredient_ids:
            if by_id[id].inventory_role not in ('central_raw','central_ready','store_local'):
                fail('recipe_ingredient_role_required','Select an explicit stock role in the product register before using this ingredient',422)
        output=by_id[recipe.product_id]
        if recipe.recipe_type=='production_recipe' and output.inventory_role!='central_ready':
            fail('recipe_output_role_required','Production output must already have the explicit central_ready role',422)
        if recipe.recipe_type=='menu_recipe' and output.inventory_role!='not_stocked':
            fail('recipe_menu_role_required','A made-to-order recipe output must explicitly use not_stocked; stocked output uses a production recipe',422)
        return []

async def append_takeaway_recipe(db,ctx,data,items,next_version):
    from app.services.recipe_governance_guard import direct_write
    from app.services.takeaway_service import TakeawayService
    from app.services.recipe_service import unit_conversion_factor
    direct_write();svc=TakeawayService(db,ctx.current)
    await svc._validate_context(brand_id=data.brand_id,branch_id=data.branch_id)
    try:
        unit_conversion_factor(items[data.output_item_id].unit,data.yield_unit)
        for line in data.ingredients:unit_conversion_factor(line.unit,items[line.item_id].unit)
    except ValueError:fail('takeaway_recipe_unit_incompatible','Recipe units must convert to the configured native stock units',422)
    if await svc._recipe_would_cycle(brand_id=data.brand_id,output_item_id=data.output_item_id,ingredient_ids={l.item_id for l in data.ingredients}):
        fail('recipe_cycle','Recipe would contain a circular ingredient dependency',422)
    row=TakeawayRecipe(company_id=ctx.current.company_id,version_no=next_version,**data.model_dump(exclude={'ingredients'}))
    db.add(row);await db.flush()
    for line in data.ingredients:db.add(TakeawayRecipeIngredient(recipe_id=row.id,**line.model_dump()))
    svc._outbox(event_type='takeaway.recipe.version_created.v1',aggregate_type='recipe',aggregate_id=row.id,
        idempotency_key='recipe:'+str(row.id)+':v'+str(next_version),payload={'output_item_id':str(row.output_item_id),
        'version_no':next_version,'publication_state':'native_governance_required_where_enabled'},brand_id=row.brand_id,branch_id=row.branch_id)
    await db.flush();return row

async def binding(ctx):
    b=await ctx.store()
    if b.business_type=='retail_pos':fail('retail_recipe_not_supported','Retail does not have recipe production')
    ctx.require('takeaway.production.manage' if b.business_type=='takeaway' else 'fb.recipe.manage')
    return b

def recipe_cost_projection(calculated):
    """Read projection only; unknown estimate is not a confirmed zero cost."""
    value = calculated.model_dump(mode='json')
    missing = not calculated.ingredients or any(
        item.cost_source == 'missing_cost_basis' for item in calculated.ingredients)
    value['cost_state'] = ('missing_cost_basis' if missing else
        'received_basis' if all(item.cost_source == 'received_purchase_order'
                                for item in calculated.ingredients)
        else 'estimate_with_native_fallback')
    if missing:
        for key in ('total_cost', 'cost_per_yield', 'gross_margin_pct'):
            value[key] = None
        for item in value['ingredients']:
            if item.get('cost_source') == 'missing_cost_basis':
                item['latest_unit_cost'] = item['cost_per_recipe'] = None
    return value


async def listing(ctx,page=1,limit=50):
    b=await binding(ctx);t=b.business_type=='takeaway';R=TakeawayRecipe if t else Recipe
    conditions=[R.company_id==ctx.current.company_id,R.brand_id==ctx.current.brand_id,or_(R.branch_id==ctx.current.branch_id,R.branch_id.is_(None))]
    async with read_transaction(b) as db:
        total=await db.scalar(select(func.count()).select_from(R).where(*conditions))
        rows=(await db.scalars(select(R).where(*conditions).order_by(R.name,R.version_no.desc(),R.id).offset((page-1)*limit).limit(limit))).all()
        if t:
            ingredients=(await db.scalars(select(TakeawayRecipeIngredient).where(TakeawayRecipeIngredient.recipe_id.in_([r.id for r in rows])))).all() if rows else []
            ingredient_ids={i.item_id for i in ingredients}
            names={str(i.id):i.name for i in (await db.scalars(select(TakeawayCatalogItem).where(TakeawayCatalogItem.company_id==ctx.current.company_id,TakeawayCatalogItem.brand_id==ctx.current.brand_id,TakeawayCatalogItem.id.in_(ingredient_ids)))).all()} if ingredient_ids else {}
            data=[{'id':str(r.id),'product_id':str(r.output_item_id),'name':r.name,'version_no':r.version_no,
                   'yield_qty':str(r.yield_qty),'yield_unit':r.yield_unit,'loss_percent':str(r.loss_percent),
                   'effective_from':r.effective_from,'effective_to':r.effective_to,'recipe_type':r.recipe_type,'recipe_scope':'brand' if r.branch_id is None else 'branch',
                   'ingredients':[{'ingredient_id':str(i.item_id),'ingredient_name':names.get(str(i.item_id),'ไม่พบชื่อในทะเบียนปัจจุบัน'),'quantity':str(i.quantity),'unit':i.unit} for i in ingredients if i.recipe_id==r.id]} for r in rows]
        else:
            from app.services.recipe_service import RecipeService
            svc=RecipeService(db);data=[]
            for r in rows:
                enriched=await svc.get_recipe(r.id,ctx.current.company_id)
                calculated=await svc._enrich_recipe(enriched,ctx.current.company_id)
                value=recipe_cost_projection(calculated)
                value['recipe_scope']='brand' if r.branch_id is None else 'branch'
                data.append(value)
    return {'data':data,'page':page,'limit':limit,'total':total,'has_more':page*limit<total,'source':b.key,
            'basis':'Native recipe versions; no production or price changes are performed by reading'}

async def create_version(ctx,command,cancel=False):
    b=await binding(ctx);p=command.data;t=b.business_type=='takeaway'
    R=TakeawayRecipe if t else Recipe;product_column=R.output_item_id if t else R.product_id
    async with transaction(b) as db:
        async def apply():
            # The original execute receipt wins before metadata/version/guard
            # checks. A same-key cancellation never removes a committed recipe.
            if command.source_key is not None and command.source_key!=b.key:fail('recipe_append_source_changed','Return to the original signed source',403)
            if command.actor_id is not None and command.actor_id!=ctx.current.user_id:fail('recipe_append_actor_changed','Return to the original recipe operator',403)
            if cancel:
                if p.branch_id!=ctx.current.branch_id or p.brand_id!=ctx.current.brand_id:fail('recipe_scope_mismatch','Cancel in the original signed brand and branch',403)
                if not command.request_hash:fail('recipe_append_original_hash_required','Cancellation requires the exact original hashed request',409)
                return {'state':'cancelled_before_append'}
            ctx.require('system.company.edit')
            if command.expected_version is None:fail('recipe_version_required','Review the latest recipe version before saving',422)
            if p.branch_id!=ctx.current.branch_id or p.brand_id!=ctx.current.brand_id:
                fail('recipe_scope_mismatch','Recipe must target the signed brand and branch',403)
            if p.selling_price is not None:fail('recipe_price_separate','Use the version-checked product editor for selling prices',422)
            if p.recipe_type not in ('menu_recipe','production_recipe'):
                fail('recipe_type_invalid','Use menu_recipe or production_recipe',422)
            if not p.name.strip() or p.yield_qty<=0 or not Decimal(0)<=p.loss_percent<Decimal(100) or not p.ingredients or len(p.ingredients)>200:
                fail('recipe_invalid_values','Name, positive yield, ingredients and loss below 100% are required',422)
            ids=[i.ingredient_id for i in p.ingredients]
            if p.product_id in ids or len(ids)!=len(set(ids)) or any(i.quantity<=0 for i in p.ingredients):
                fail('recipe_invalid_ingredients','Use distinct positive ingredients without consuming the output',422)
            if p.effective_from and p.effective_to and p.effective_from>p.effective_to:
                fail('recipe_invalid_dates','Effective dates must be ordered',422)
            await db.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:key,0))'),{'key':f'recipe-publish:{ctx.current.company_id}:{ctx.current.brand_id}'})
            key=b.key+'|recipe|'+str(p.product_id)
            await db.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:key,0))'),{'key':key})
            latest=int(await db.scalar(select(func.coalesce(func.max(R.version_no),0)).where(R.company_id==ctx.current.company_id,
                R.brand_id==ctx.current.brand_id,R.branch_id==ctx.current.branch_id,product_column==p.product_id)) or 0)
            if latest!=command.expected_version or p.version_no!=latest+1:
                fail('recipe_version_conflict','Recipe changed; review latest version before creating another')
            if t:
                wanted={p.product_id,*ids}
                items={r.id:r for r in (await db.scalars(select(TakeawayCatalogItem).where(TakeawayCatalogItem.company_id==ctx.current.company_id,
                    TakeawayCatalogItem.brand_id==ctx.current.brand_id,TakeawayCatalogItem.id.in_(wanted),TakeawayCatalogItem.is_active.is_(True)))).all()}
                if set(items)!=wanted:fail('recipe_item_scope_mismatch','Recipe item is unavailable in the signed brand',403)
                if p.recipe_type not in ('menu_recipe','production_recipe'):
                    fail('recipe_type_invalid','Use menu_recipe or production_recipe',422)
                native=TakeawayRecipeCreate(brand_id=p.brand_id,branch_id=p.branch_id,output_item_id=p.product_id,
                    recipe_type='sale' if p.recipe_type=='menu_recipe' else 'production',effective_from=p.effective_from,effective_to=p.effective_to,
                    name=p.name,yield_qty=p.yield_qty,yield_unit=p.yield_unit,loss_percent=p.loss_percent,
                    ingredients=[TakeawayRecipeIngredientCreate(item_id=i.ingredient_id,sku=items[i.ingredient_id].sku,quantity=i.quantity,unit=i.unit,sort_order=n) for n,i in enumerate(p.ingredients)])
                row=await append_takeaway_recipe(db,ctx,native,items,latest+1)
                result={'id':str(row.id),'version_no':row.version_no,'historical_rows_updated':False}
            else:
                await products(db,ctx,[SimpleNamespace(product_id=id) for id in {p.product_id,*ids}])
                from app.services.recipe_service import RecipeService
                svc=CandidateRecipeService(db)
                row,updates=await svc.create_recipe(ctx.current.company_id,p,ctx.current.user_id)
                enriched=await svc._enrich_recipe(row,ctx.current.company_id,updates)
                result={'recipe':recipe_cost_projection(enriched),'inventory_updates':[u.model_dump(mode='json') for u in updates],
                        'historical_rows_updated':False}
            await record(db,ctx,'recipe.version.create',row.id,None,{'version':latest+1,'product_id':str(p.product_id)})
            return result
        return await execute(db,ctx,b,'recipe.version.create',command,apply)

async def current_version(ctx,product_id):
    b=await binding(ctx);R=TakeawayRecipe if b.business_type=='takeaway' else Recipe
    column=R.output_item_id if R is TakeawayRecipe else R.product_id
    async with read_transaction(b) as db:
        latest=await db.scalar(select(func.coalesce(func.max(R.version_no),0)).where(R.company_id==ctx.current.company_id,
            R.brand_id==ctx.current.brand_id,R.branch_id==ctx.current.branch_id,column==product_id))
    return {'product_id':str(product_id),'version':int(latest or 0)}


async def append_outcome(ctx,key):
    from .storage import commands
    from .commands import scope_key
    b=await binding(ctx)
    async with read_transaction(b) as db:
        row=(await db.execute(select(commands).where(commands.c.scope_key==scope_key(ctx,b),commands.c.key==key,
            commands.c.operation=='recipe.version.create'))).mappings().one_or_none()
    if row is None:return {'state':'unknown','key':key,'source':b.key,'final':False}
    if str(row['actor_id'])!=str(ctx.current.user_id):fail('recipe_append_original_actor_required','Return to the original recipe operator',403)
    if not row['client_request_hash'] or len(row['client_request_hash'])!=64 or any(c not in '0123456789abcdef' for c in row['client_request_hash']):fail('recipe_append_legacy_evidence_missing','Historical receipt has no original client hash; it cannot be adopted as this pending request',409)
    result=row['result']
    cancelled=result.get('state')=='cancelled_before_append'
    if not cancelled:
        recipe=result.get('recipe',result)
        try:
            from uuid import UUID
            UUID(recipe['id'])
            if not isinstance(recipe['version_no'],int) or recipe['version_no']<1 or result.get('historical_rows_updated') is not False:raise ValueError()
        except (ValueError,TypeError,KeyError):fail('recipe_append_outcome_evidence_missing','Original recipe append outcome is not qualified',409)
    return {'state':'rejected' if cancelled else 'committed','key':key,'source':b.key,'requestHash':row['client_request_hash'],'final':True,'result':result}


async def append_context(ctx):
    """Fresh signed source for recovery even when creation capability is off."""
    b=await binding(ctx)
    return {'source':b.key,'company_id':str(ctx.current.company_id),'brand_id':str(ctx.current.brand_id),
        'branch_id':str(ctx.current.branch_id),'actor_id':str(ctx.current.user_id)}
