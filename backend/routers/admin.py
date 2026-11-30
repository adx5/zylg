# backend/routers/admin.py (运营端接口：鉴权 + 城市隔离 + 风控/实名人工复核)
from datetime import datetime, timedelta
import json
import secrets

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, update

from database import get_db
from models import (
    AuditLog, ContentAudit, CooperationEntity, InvitationCode, Job, JobPublishPath,
    ProviderCertificate, ProviderService, Report, User, Verification,
)
from core.security import admin_required, is_hq_role
from services.content_audit import audit_content

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _city_scope(query, current_user: User, model):
    """总台角色看全量，属地角色只看本城"""
    if is_hq_role(current_user):
        return query
    return query.where(model.city_id == current_user.city_id)


def _check_city(resource_city_id, current_user: User):
    if not is_hq_role(current_user) and resource_city_id != current_user.city_id:
        raise HTTPException(status_code=403, detail="越权拦截：无权操作其他城市的数据")


# ==============================================================
# 概览
# ==============================================================
@router.get("/stats")
async def get_stats(db: AsyncSession = Depends(get_db),
                    current_user: User = Depends(admin_required)):
    total_users = (await db.execute(
        _city_scope(select(func.count(User.id)), current_user, User))).scalar()

    total_jobs = (await db.execute(
        _city_scope(select(func.count(Job.id)), current_user, Job))).scalar()

    pending_query = select(func.count(CooperationEntity.id)).where(
        CooperationEntity.status == 'pending',
        func.coalesce(CooperationEntity.name, "") != "")
    pending_companies = (await db.execute(
        _city_scope(pending_query, current_user, CooperationEntity))).scalar()

    # 风控/实名待办（新增，供管理端「待办」展示用）
    risk_query = select(func.count(Job.id)).where(Job.risk_status == 'review')
    risk_jobs = (await db.execute(_city_scope(risk_query, current_user, Job))).scalar()

    verify_query = select(func.count(Verification.id)).where(Verification.status == 'manual_review')
    pending_verifications = (await db.execute(
        _city_scope(verify_query, current_user, Verification))).scalar()

    # 待办汇总（真实统计，供管理端首页待办清单）
    def _pending_entities(kind: str):
        q = select(func.count(CooperationEntity.id)).where(
            CooperationEntity.status == 'pending',
            CooperationEntity.type == kind,
            func.coalesce(CooperationEntity.name, "") != "")
        return q

    agent_pending = (await db.execute(
        _city_scope(_pending_entities('agent'), current_user, CooperationEntity))).scalar() or 0
    provider_pending = (await db.execute(
        _city_scope(_pending_entities('provider'), current_user, CooperationEntity))).scalar() or 0

    ai_risk = (await db.execute(_city_scope(
        select(func.count(ContentAudit.id)).where(
            ContentAudit.decision == 'blocked', ContentAudit.resolved == False),
        current_user, ContentAudit))).scalar() or 0

    report_pending = (await db.execute(_city_scope(
        select(func.count(Report.id)).where(Report.status == 'pending'),
        current_user, Report))).scalar() or 0

    return {"code": 0, "data": {
        "total_users": total_users,
        "total_jobs": total_jobs,
        "pending_companies": pending_companies,
        "risk_jobs": risk_jobs,
        "pending_verifications": pending_verifications,
        "todos": {
            "company": pending_companies,
            "agent": agent_pending,
            "provider": provider_pending,
            "ai_risk": ai_risk,
            "report": report_pending,
            "revisit": 0,
        },
    }}


@router.get("/companies")
async def get_companies(db: AsyncSession = Depends(get_db),
                        current_user: User = Depends(admin_required)):
    # 过滤掉自动注册产生的「无名称空壳备案」，避免污染审核队列（BUG-06）
    query = select(CooperationEntity).where(
        func.coalesce(CooperationEntity.name, "") != ""
    ).order_by(CooperationEntity.status.asc(), CooperationEntity.id.desc())
    query = _city_scope(query, current_user, CooperationEntity)
    res = await db.execute(query)
    return {"code": 0, "data": res.scalars().all()}


@router.get("/jobs")
async def get_all_jobs(db: AsyncSession = Depends(get_db),
                       current_user: User = Depends(admin_required)):
    query = select(Job, CooperationEntity.name).join(
        CooperationEntity, Job.merchant_id == CooperationEntity.user_id).order_by(
        Job.id.desc())
    query = _city_scope(query, current_user, Job)

    result = await db.execute(query)
    data = []
    for job, entity_name in result.all():
        job_dict = job.__dict__.copy()
        job_dict.pop("_sa_instance_state", None)
        job_dict["company_name"] = entity_name
        data.append(job_dict)
    return {"code": 0, "data": data}


class ContentAuditReq(BaseModel):
    pass_verify: bool
    reason: str = ""


@router.get("/content-audits")
async def list_content_audits(status: str = "blocked",
                              db: AsyncSession = Depends(get_db),
                              current_user: User = Depends(admin_required)):
    """内容审核拦截队列（AI 语义审核命中）"""
    query = select(ContentAudit).order_by(ContentAudit.id.desc()).limit(200)
    if status == "blocked":
        query = query.where(ContentAudit.decision == "blocked", ContentAudit.resolved == False)
    query = _city_scope(query, current_user, ContentAudit)

    rows = (await db.execute(query)).scalars().all()
    return {"code": 0, "data": [{
        "id": a.id,
        "biz_type": a.biz_type,
        "biz_id": a.biz_id,
        "title": a.title or "",
        "decision": a.decision,
        "reason": a.reason or "",
        "source": a.source or "",
        "model": a.model or "",
        "resolved": bool(a.resolved),
        "created_at": a.created_at.strftime("%Y-%m-%d %H:%M") if a.created_at else "",
    } for a in rows]}


@router.post("/content-audits/{audit_id}/resolve")
async def resolve_content_audit(audit_id: int, req: ContentAuditReq,
                                db: AsyncSession = Depends(get_db),
                                current_user: User = Depends(admin_required)):
    """审核员处理：放行（覆盖 risk_status=pass）或维持拦截"""
    record = await db.get(ContentAudit, audit_id)
    if not record:
        raise HTTPException(status_code=404, detail="记录不存在")
    _check_city(record.city_id, current_user)

    record.resolved = True
    record.resolved_by = current_user.id
    record.resolved_at = datetime.utcnow()

    if req.pass_verify and record.biz_type == "job":
        job = await db.get(Job, record.biz_id)
        if job:
            job.risk_status = "pass"
    if req.pass_verify and record.biz_type == "service":
        svc = await db.get(ProviderService, record.biz_id)
        if svc:
            svc.status = "active"

    db.add(AuditLog(
        operator_id=current_user.id,
        city_id=record.city_id,
        action="内容审核放行" if req.pass_verify else "内容审核维持拦截",
        target_type=record.biz_type,
        target_id=record.biz_id,
        detail=f"{record.title}；{req.reason}",
    ))
    await db.commit()
    return {"code": 0, "message": "已放行" if req.pass_verify else "已维持拦截"}


class InvitationCreateReq(BaseModel):
    channel: str = "invite"
    city_id: str | None = None
    role_hint: str | None = None
    quota: int = 1
    days: int = 30


class InvitationActionReq(BaseModel):
    days: int = 7
    reason: str = ""


@router.get("/invitation-codes/stats")
async def invitation_code_stats(db: AsyncSession = Depends(get_db),
                                current_user: User = Depends(admin_required)):
    """地推渠道统计：生成数 / 核销数 / 核销率 / 平均核销天数（按 channel 聚合）"""
    if current_user.role not in ("hq_admin", "hq_ops", "city_ops"):
        raise HTTPException(status_code=403, detail="无权限查看渠道统计")

    query = select(InvitationCode)
    if current_user.role == "city_ops":
        query = query.where(InvitationCode.city_id == current_user.city_id)
    rows = (await db.execute(query)).scalars().all()

    agg: dict[str, dict] = {}
    for r in rows:
        ch = r.channel or "invite"
        item = agg.setdefault(ch, {
            "channel": ch, "generated": 0, "used": 0, "quota": 0, "use_days": [],
        })
        item["generated"] += 1
        item["used"] += r.used_count or 0
        item["quota"] += r.quota or 0
        if r.first_used_at and r.created_at:
            item["use_days"].append((r.first_used_at - r.created_at).total_seconds() / 86400)

    data = []
    for ch, item in sorted(agg.items(), key=lambda kv: -kv[1]["used"]):
        days = item.pop("use_days")
        quota = item["quota"] or 0
        data.append({
            **item,
            "activation_rate": round((item["used"] / quota * 100) if quota else 0, 1),
            "avg_use_days": round(sum(days) / len(days), 1) if days else None,
        })

    return {"code": 0, "data": data}


@router.post("/invitation-codes/{code_id}/disable")
async def disable_invitation_code(code_id: int, req: InvitationActionReq | None = None,
                                  db: AsyncSession = Depends(get_db),
                                  current_user: User = Depends(admin_required)):
    if current_user.role not in ("hq_admin", "hq_ops", "city_ops"):
        raise HTTPException(status_code=403, detail="无权限禁用邀请码")
    row = await db.get(InvitationCode, code_id)
    if not row:
        raise HTTPException(status_code=404, detail="邀请码不存在")
    if current_user.role == "city_ops" and row.city_id != current_user.city_id:
        raise HTTPException(status_code=403, detail="越权拦截：仅能操作本城邀请码")

    row.status = "disabled"
    db.add(AuditLog(operator_id=current_user.id, city_id=row.city_id,
                    action="禁用邀请码", target_type="invitation_code", target_id=row.id,
                    detail=(req.reason if req else "") or ""))
    await db.commit()
    return {"code": 0, "message": "已禁用"}


@router.post("/invitation-codes/{code_id}/extend")
async def extend_invitation_code(code_id: int, req: InvitationActionReq,
                                 db: AsyncSession = Depends(get_db),
                                 current_user: User = Depends(admin_required)):
    if current_user.role not in ("hq_admin", "hq_ops", "city_ops"):
        raise HTTPException(status_code=403, detail="无权限延期邀请码")
    row = await db.get(InvitationCode, code_id)
    if not row:
        raise HTTPException(status_code=404, detail="邀请码不存在")
    if current_user.role == "city_ops" and row.city_id != current_user.city_id:
        raise HTTPException(status_code=403, detail="越权拦截：仅能操作本城邀请码")

    days = max(1, min(int(req.days or 7), 90))
    base = row.expires_at if row.expires_at and row.expires_at > datetime.utcnow() else datetime.utcnow()
    row.expires_at = base + timedelta(days=days)
    if row.status == "disabled":
        row.status = "active"
    db.add(AuditLog(operator_id=current_user.id, city_id=row.city_id,
                    action="延期邀请码", target_type="invitation_code", target_id=row.id,
                    detail=f"+{days} 天；{req.reason}"))
    await db.commit()
    return {"code": 0, "message": "已延期", "data": {
        "expires_at": row.expires_at.strftime("%Y-%m-%d")}}


@router.get("/publish-paths")
async def list_publish_paths(status: str = "pending_review",
                             db: AsyncSession = Depends(get_db),
                             current_user: User = Depends(admin_required)):
    """发岗档案列表（代发路径审核 + 指定主档案）"""
    query = select(JobPublishPath, Job.title).join(
        Job, Job.id == JobPublishPath.job_id
    ).order_by(JobPublishPath.id.desc()).limit(200)
    if status != "all":
        query = query.where(JobPublishPath.status == status)
    query = _city_scope(query, current_user, JobPublishPath)

    rows = (await db.execute(query)).all()
    return {"code": 0, "data": [{
        "id": p.id, "job_id": p.job_id, "job_title": title,
        "path_type": p.path_type, "is_main_record": bool(p.is_main_record),
        "status": p.status, "city_id": p.city_id,
        "created_at": p.created_at.strftime("%Y-%m-%d %H:%M") if p.created_at else "",
    } for p, title in rows]}


@router.post("/publish-paths/{path_id}/set-main")
async def set_main_publish_path(path_id: int, db: AsyncSession = Depends(get_db),
                                current_user: User = Depends(admin_required)):
    """运营指定主发岗档案（B 端不可自选，防副档案绕过审核）"""
    if current_user.role not in ("hq_admin", "hq_ops", "city_ops", "city_gov"):
        raise HTTPException(status_code=403, detail="无权限指定主档案")

    path = await db.get(JobPublishPath, path_id)
    if not path:
        raise HTTPException(status_code=404, detail="发岗路径不存在")
    _check_city(path.city_id, current_user)

    await db.execute(
        update(JobPublishPath)
        .where(JobPublishPath.job_id == path.job_id, JobPublishPath.is_main_record == True)
        .values(is_main_record=False)
    )
    path.is_main_record = True
    path.updated_at = datetime.utcnow()

    job = await db.get(Job, path.job_id)
    if job:
        job.main_path_type = path.path_type

    db.add(AuditLog(
        operator_id=current_user.id, city_id=path.city_id,
        action="指定主发岗档案", target_type="job_publish_path", target_id=path.id,
        detail=f"job_id={path.job_id}, path_type={path.path_type}",
    ))
    await db.commit()
    return {"code": 0, "message": "已指定为主档案"}


@router.get("/invitation-codes")
async def list_invitation_codes(db: AsyncSession = Depends(get_db),
                                current_user: User = Depends(admin_required)):
    if current_user.role not in ("hq_admin", "hq_ops", "city_ops"):
        raise HTTPException(status_code=403, detail="仅总台超管/运营或属地运营可查看邀请码")
    query = select(InvitationCode).order_by(InvitationCode.id.desc()).limit(200)
    if current_user.role == "city_ops":
        query = query.where(InvitationCode.city_id == current_user.city_id)
    rows = (await db.execute(query)).scalars().all()
    return {"code": 0, "data": [{
        "id": r.id, "code": r.code, "channel": r.channel, "city_id": r.city_id,
        "role_hint": r.role_hint, "quota": r.quota, "used_count": r.used_count,
        "status": r.status,
        "expires_at": r.expires_at.strftime("%Y-%m-%d") if r.expires_at else "",
    } for r in rows]}


@router.post("/invitation-codes")
async def create_invitation_code(req: InvitationCreateReq,
                                 db: AsyncSession = Depends(get_db),
                                 current_user: User = Depends(admin_required)):
    if current_user.role not in ("hq_admin", "hq_ops", "city_ops"):
        raise HTTPException(status_code=403, detail="仅总台超管/运营或属地运营可生成邀请码")

    # 属地运营只能生成本城邀请码，且单码配额受限（防黄牛倒卖）
    if current_user.role == "city_ops":
        req.city_id = current_user.city_id
        req.quota = min(req.quota, 20)
        req.days = min(req.days, 30)

    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    code = "".join(secrets.choice(alphabet) for _ in range(10))
    row = InvitationCode(
        code=code,
        channel=req.channel or "invite",
        city_id=req.city_id,
        role_hint=req.role_hint,
        quota=max(1, req.quota),
        used_count=0,
        status="active",
        expires_at=datetime.utcnow() + timedelta(days=max(1, req.days)),
        created_by=current_user.id,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return {"code": 0, "data": {"id": row.id, "code": row.code, "quota": row.quota,
                                "expires_at": row.expires_at.strftime("%Y-%m-%d")}}


@router.post("/scheduler/auto-finish")
async def trigger_auto_finish_manually(current_user: User = Depends(admin_required)):
    """手动触发一次超时自动结单（Sprint 0 验证用，仅总台超管/运营）"""
    if current_user.role not in ("hq_admin", "hq_ops"):
        raise HTTPException(status_code=403, detail="仅总台超管/运营可手动触发定时任务")

    from scheduler import auto_finish_jobs
    stats = await auto_finish_jobs(force=True)
    return {"code": 0, "data": stats}


@router.get("/reports")
async def list_reports(status: str = "pending",
                       db: AsyncSession = Depends(get_db),
                       current_user: User = Depends(admin_required)):
    """信息举报待核实队列"""
    query = select(Report).where(Report.status == status).order_by(Report.id.desc()).limit(100)
    query = _city_scope(query, current_user, Report)
    rows = (await db.execute(query)).scalars().all()
    return {"code": 0, "data": [{
        "id": r.id,
        "target_id": r.target_id,
        "reason": r.reason or "",
        "status": r.status,
        "created_at": r.created_at.strftime("%Y-%m-%d %H:%M") if r.created_at else "",
    } for r in rows]}


@router.post("/jobs/{job_id}/recheck")
async def recheck_job_content(job_id: int, db: AsyncSession = Depends(get_db),
                              current_user: User = Depends(admin_required)):
    """审核员对岗位跑一次 AI 语义复检（真实调用模型）"""
    job = await db.get(Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="岗位不存在")
    _check_city(job.city_id, current_user)

    audit = await audit_content(job.title, job.description or "", job.requirement or "", job.salary or "")
    job.risk_status = "blocked" if audit["decision"] == "blocked" else "pass"
    job.risk_points = json.dumps({**audit, "by": "admin_recheck"}, ensure_ascii=False)
    job.risk_checked_at = datetime.utcnow()

    db.add(AuditLog(
        operator_id=current_user.id, city_id=job.city_id, action="AI 语义复检",
        target_type="job", target_id=job.id,
        detail=f"{audit['decision']}：{audit.get('reason', '')}",
    ))
    await db.commit()
    return {"code": 0, "data": audit}


@router.post("/jobs/{job_id}/offline")
async def admin_offline_job(job_id: int, db: AsyncSession = Depends(get_db),
                            current_user: User = Depends(admin_required)):
    """管理员强制下架岗位"""
    job = await db.get(Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="岗位不存在")
    _check_city(job.city_id, current_user)

    job.publish_status = "stopped"
    db.add(AuditLog(
        operator_id=current_user.id, city_id=job.city_id, action="管理员强制下架岗位",
        target_type="job", target_id=job.id, detail=job.title or "",
    ))
    await db.commit()
    return {"code": 0, "message": "已下架"}


class CertificateReviewReq(BaseModel):
    pass_verify: bool
    reason: str = ""


@router.get("/certificates")
async def list_certificates(status: str = "pending",
                            db: AsyncSession = Depends(get_db),
                            current_user: User = Depends(admin_required)):
    """服务商技能证书待审列表"""
    query = select(ProviderCertificate, User.phone, User.real_name).join(
        User, ProviderCertificate.provider_id == User.id
    ).where(ProviderCertificate.status == status).order_by(ProviderCertificate.id.desc()).limit(200)
    query = _city_scope(query, current_user, ProviderCertificate)

    rows = (await db.execute(query)).all()
    return {"code": 0, "data": [{
        "id": c.id,
        "provider_id": c.provider_id,
        "phone": phone,
        "provider_name": real_name or "服务商",
        "title": c.title,
        "image_url": c.image_url,
        "status": c.status,
        "created_at": c.created_at.strftime("%Y-%m-%d") if c.created_at else "",
    } for c, phone, real_name in rows]}


@router.post("/certificates/{cert_id}/review")
async def review_certificate(cert_id: int, req: CertificateReviewReq,
                             db: AsyncSession = Depends(get_db),
                             current_user: User = Depends(admin_required)):
    cert = await db.get(ProviderCertificate, cert_id)
    if not cert:
        raise HTTPException(status_code=404, detail="证书不存在")
    _check_city(cert.city_id, current_user)

    cert.status = "verified" if req.pass_verify else "rejected"

    db.add(AuditLog(
        operator_id=current_user.id,
        city_id=cert.city_id,
        action="服务商证书审核通过" if req.pass_verify else "服务商证书审核驳回",
        target_type="provider_certificate",
        target_id=cert.id,
        detail=f"{cert.title}；{req.reason}",
    ))
    await db.commit()
    return {"code": 0, "message": "已通过" if req.pass_verify else "已驳回"}


# ==============================================================
# 风控人工复核（第一层规则命中 review / blocked 的岗位）
# ==============================================================
class RiskReviewReq(BaseModel):
    pass_risk: bool
    reason: str = ""


@router.get("/risk/jobs")
async def list_risk_jobs(status: str = "review",
                         db: AsyncSession = Depends(get_db),
                         current_user: User = Depends(admin_required)):
    """status: review(待复核) / blocked(已拦截) / pass(已放行)"""
    query = select(Job, CooperationEntity.name).join(
        CooperationEntity, Job.merchant_id == CooperationEntity.user_id
    ).where(Job.risk_status == status).order_by(Job.id.desc()).limit(200)
    query = _city_scope(query, current_user, Job)

    result = await db.execute(query)
    data = []
    for job, company_name in result.all():
        data.append({
            "id": job.id,
            "title": job.title,
            "company_name": company_name,
            "city_id": job.city_id,
            "salary": job.salary,
            "publish_status": job.publish_status,
            "risk_status": job.risk_status,
            "risk_score": job.risk_score,
            "risk_points": job.risk_points,
            "created_at": job.created_at.strftime("%Y-%m-%d %H:%M") if job.created_at else "",
        })
    return {"code": 0, "data": data}


@router.post("/risk/jobs/{job_id}/review")
async def review_risk_job(job_id: int, req: RiskReviewReq,
                          db: AsyncSession = Depends(get_db),
                          current_user: User = Depends(admin_required)):
    job = await db.get(Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="岗位不存在")

    _check_city(job.city_id, current_user)

    job.risk_status = "pass" if req.pass_risk else "blocked"
    job.risk_checked_at = datetime.utcnow()

    db.add(AuditLog(
        operator_id=current_user.id,
        city_id=job.city_id,
        action="岗位风控放行" if req.pass_risk else "岗位风控拦截",
        target_type="job",
        target_id=job.id,
        detail=req.reason or "",
    ))

    await db.commit()
    return {"code": 0, "message": "已放行，企业可自行上架" if req.pass_risk else "已维持拦截"}


class RechargeReq(BaseModel):
    points: float
    reason: str = ""


@router.post("/companies/{entity_id}/recharge")
async def recharge_promotion(entity_id: int, req: RechargeReq,
                             db: AsyncSession = Depends(get_db),
                             current_user: User = Depends(admin_required)):
    """企业推广余额充值（线下对公转账后由运营记账，平台不做资金代收付）"""
    entity = await db.get(CooperationEntity, entity_id)
    if not entity:
        raise HTTPException(status_code=404, detail="企业不存在")
    _check_city(entity.city_id, current_user)

    if req.points <= 0:
        raise HTTPException(status_code=400, detail="充值积分必须大于 0")

    entity.promotion_balance = (entity.promotion_balance or 0) + req.points

    db.add(AuditLog(
        operator_id=current_user.id,
        city_id=entity.city_id,
        action="企业推广余额充值",
        target_type="cooperation_entity",
        target_id=entity.id,
        detail=f"+{req.points} 分，余额 {entity.promotion_balance} 分；{req.reason}",
    ))
    await db.commit()
    return {"code": 0, "message": "充值成功", "data": {"promotion_balance": entity.promotion_balance}}


# ==============================================================
# 实名认证人工复核（人脸比对失败 / 证件模糊 / 疑似冒用）
# ==============================================================
class VerifyReviewReq(BaseModel):
    pass_verify: bool
    reason: str = ""


@router.get("/verifications")
async def list_verifications(status: str = "manual_review",
                             db: AsyncSession = Depends(get_db),
                             current_user: User = Depends(admin_required)):
    query = select(Verification, User.phone, User.real_name, User.nickname).join(
        User, Verification.user_id == User.id
    ).where(Verification.status == status).order_by(Verification.id.desc()).limit(200)
    query = _city_scope(query, current_user, Verification)

    result = await db.execute(query)
    data = []
    for rec, phone, real_name, nickname in result.all():
        data.append({
            "id": rec.id,
            "user_id": rec.user_id,
            "phone": phone,
            "real_name": real_name or nickname,
            "city_id": rec.city_id,
            "scene": rec.scene,
            "provider": rec.provider,
            "status": rec.status,
            "liveness_score": rec.liveness_score,
            "similarity_score": rec.similarity_score,
            "reject_reason": rec.reject_reason,
            "created_at": rec.created_at.strftime("%Y-%m-%d %H:%M") if rec.created_at else "",
        })
    return {"code": 0, "data": data}


@router.post("/verifications/{verification_id}/review")
async def review_verification(verification_id: int, req: VerifyReviewReq,
                              db: AsyncSession = Depends(get_db),
                              current_user: User = Depends(admin_required)):
    rec = await db.get(Verification, verification_id)
    if not rec:
        raise HTTPException(status_code=404, detail="核验记录不存在")

    _check_city(rec.city_id, current_user)

    # 不能审核自己的实名记录
    if rec.user_id == current_user.id:
        raise HTTPException(status_code=403, detail="越权拦截：不能审核自己的实名记录")

    new_status = "verified" if req.pass_verify else "rejected"
    rec.status = new_status
    rec.reviewer_id = current_user.id
    rec.reviewed_at = datetime.utcnow()
    rec.reject_reason = "" if req.pass_verify else (req.reason or "人工复核未通过")

    user = await db.get(User, rec.user_id)
    if user:
        user.verify_status = new_status

    db.add(AuditLog(
        operator_id=current_user.id,
        city_id=rec.city_id,
        action="实名人工复核通过" if req.pass_verify else "实名人工复核驳回",
        target_type="verification",
        target_id=rec.id,
        detail=req.reason or "",
    ))

    await db.commit()
    return {"code": 0, "message": "已通过" if req.pass_verify else "已驳回"}
