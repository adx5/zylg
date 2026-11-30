# (企业业务接口：信息维护与备案提交)
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from typing import Optional
from datetime import datetime, timedelta
from database import get_db
from models import CooperationEntity, Job, JobApplication, User
from core.security import get_current_user_id
from sqlalchemy.orm.attributes import flag_modified
import os

router = APIRouter(prefix="/api/merchant", tags=["merchant"])

# 加热置顶每天消耗的推广积分（与 jobs.py 保持一致）
BOOST_POINTS_PER_DAY = int(os.environ.get("BOOST_POINTS_PER_DAY", "30"))


class MerchantInfoReq(BaseModel):
    company_name: str
    industry: str
    cover_image: Optional[str] = ""
    intro: str
    intro_images: Optional[str] = ""
    province: str
    city: str
    district: str
    address_detail: str
    landmark: Optional[str] = ""
    contact_phone: str
    phone_time: str


@router.get("/info")
async def get_merchant_info(db: AsyncSession = Depends(get_db), user_id: int = Depends(get_current_user_id)):
    res = await db.execute(select(CooperationEntity).where(CooperationEntity.user_id == user_id))
    entity = res.scalar_one_or_none()
    if not entity: raise HTTPException(status_code=404, detail="档案不存在")
    return {"code": 0, "data": entity}


@router.put("/info")
async def update_merchant_info(req: MerchantInfoReq, db: AsyncSession = Depends(get_db),
                               user_id: int = Depends(get_current_user_id)):
    res = await db.execute(select(CooperationEntity).where(CooperationEntity.user_id == user_id))
    entity = res.scalar_one_or_none()
    if not entity: raise HTTPException(status_code=404, detail="档案不存在")

    entity.name = req.company_name
    images_list = req.intro_images.split(",") if req.intro_images else []

    entity.ext_info = {
        "industry": req.industry, "cover_image": req.cover_image, "intro": req.intro,
        "intro_images": images_list, "province": req.province, "city": req.city,
        "district": req.district, "address_detail": req.address_detail,
        "landmark": req.landmark, "contact_phone": req.contact_phone, "phone_time": req.phone_time
    }
    flag_modified(entity, "ext_info")
    await db.commit()
    return {"code": 0, "message": "公开信息保存成功"}


@router.get("/balance")
async def get_balance(db: AsyncSession = Depends(get_db), user_id: int = Depends(get_current_user_id)):
    """企业推广积分余额（发布岗位时展示可用额度）"""
    res = await db.execute(select(CooperationEntity).where(CooperationEntity.user_id == user_id))
    entity = res.scalar_one_or_none()
    if not entity:
        raise HTTPException(status_code=404, detail="档案不存在")
    return {"code": 0, "data": {
        "promotion_balance": entity.promotion_balance or 0,
        "status": entity.status,
        "boost_points_per_day": BOOST_POINTS_PER_DAY,
    }}


@router.get("/dashboard")
async def get_dashboard(db: AsyncSession = Depends(get_db), user_id: int = Depends(get_current_user_id)):
    """企业工作台：全部来自真实业务数据（今日按北京时间零点切分）"""
    utc_now = datetime.utcnow()
    # 北京时间当天 0 点对应的 UTC 时间
    local_now = utc_now + timedelta(hours=8)
    day_start_local = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    day_start = day_start_local - timedelta(hours=8)

    job_ids_subq = select(Job.id).where(Job.merchant_id == user_id).subquery()
    job_ids = select(Job.id).where(Job.merchant_id == user_id)

    views_total = (await db.execute(
        select(func.coalesce(func.sum(Job.views), 0)).where(Job.merchant_id == user_id))).scalar() or 0

    applies_today = (await db.execute(
        select(func.count(JobApplication.id)).where(
            JobApplication.job_id.in_(job_ids),
            JobApplication.created_at >= day_start))).scalar() or 0

    hired_today = (await db.execute(
        select(func.count(JobApplication.id)).where(
            JobApplication.job_id.in_(job_ids),
            JobApplication.hired_time >= day_start))).scalar() or 0

    # 最新报名（5 条）
    rows = (await db.execute(
        select(JobApplication, Job.title, User.nickname, User.real_name)
        .join(Job, Job.id == JobApplication.job_id)
        .join(User, User.id == JobApplication.worker_id)
        .where(Job.merchant_id == user_id)
        .order_by(JobApplication.id.desc()).limit(5))).all()

    def rel_time(dt):
        if not dt:
            return ""
        diff = (utc_now - dt).total_seconds()
        if diff < 60:
            return "刚刚报名"
        if diff < 3600:
            return f"{int(diff // 60)}分钟前报名"
        if diff < 86400:
            return f"{int(diff // 3600)}小时前报名"
        return f"{int(diff // 86400)}天前报名"

    def mask(name):
        return (name[0] + "**") if name else "求职者"

    latest = [{
        "id": app.id,
        "name": mask(real_name or nickname),
        "job": title,
        "time": rel_time(app.created_at),
        "status": app.status,
    } for app, title, nickname, real_name in rows]

    # 热招 TOP3：按报名数排序
    top_rows = (await db.execute(
        select(
            Job.id, Job.title, Job.headcount,
            func.count(JobApplication.id).label("applies"),
            func.sum(func.coalesce(JobApplication.settled_points, 0)).label("dummy"),
        )
        .outerjoin(JobApplication, JobApplication.job_id == Job.id)
        .where(Job.merchant_id == user_id, Job.publish_status == "active")
        .group_by(Job.id, Job.title, Job.headcount)
        .order_by(func.count(JobApplication.id).desc(), Job.id.desc())
        .limit(3))).all()

    top_jobs = []
    for jid, title, headcount, applies, _ in top_rows:
        hired = (await db.execute(
            select(func.count(JobApplication.id)).where(
                JobApplication.job_id == jid,
                JobApplication.status.in_([5, 7, 8])))).scalar() or 0
        top_jobs.append({
            "id": jid,
            "title": title,
            "hired": hired,
            "total": headcount or 0,
            "applies": applies or 0,
        })

    return {"code": 0, "data": {
        "views_total": int(views_total),
        "applies_today": int(applies_today),
        "hired_today": int(hired_today),
        "latest_applies": latest,
        "top_jobs": top_jobs,
    }}


class VerifyReq(BaseModel):
    license_img: str
    credit_code: str
    contact_name: str
    id_front: str
    id_back: str
    contact_phone: str


@router.post("/verify")
async def submit_verify(req: VerifyReq, db: AsyncSession = Depends(get_db),
                        user_id: int = Depends(get_current_user_id)):
    res = await db.execute(select(CooperationEntity).where(CooperationEntity.user_id == user_id))
    entity = res.scalar_one_or_none()
    if not entity: raise HTTPException(status_code=404, detail="档案不存在")

    if not entity.ext_info: entity.ext_info = {}
    entity.ext_info.update({
        "license_img": req.license_img, "credit_code": req.credit_code,
        "contact_name": req.contact_name, "id_front": req.id_front,
        "id_back": req.id_back, "contact_phone": req.contact_phone
    })
    flag_modified(entity, "ext_info")

    entity.status = "pending"
    entity.reject_reason = ""  # 重提清空驳回原因
    await db.commit()

    return {"code": 0, "message": "资料已提交，等待平台审核"}