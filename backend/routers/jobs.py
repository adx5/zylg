# backend/routers/jobs.py (岗位业务接口：全量完整版，包含流水与幂等)
from fastapi import APIRouter, Depends, HTTPException, Header
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from typing import Optional
from datetime import datetime, timedelta
from database import get_db
# 🚨 核心修复：补上了 PointTransaction 的导入
from models import Job, JobApplication, User, CooperationEntity, Notification, Review, Interview, ApplicationLog, \
    PointTransaction, City, JobPromotion, ContentAudit, JobPublishPath, ResponsibilityChain
from services.chain_hash import (
    MAX_FILES, compute_chain_hash, fetch_file_sha256, verify_contract_files,
)
from core.security import get_current_user, get_optional_user, require_roles, apply_city_filter, verify_resource_city
from services.risk_rules import evaluate_job
from services.content_audit import audit_content
from services.promotion import award_promotion
import json
import os

router = APIRouter(prefix="/api/jobs", tags=["jobs"])

# 加热置顶：每天消耗的企业推广积分
BOOST_POINTS_PER_DAY = int(os.environ.get("BOOST_POINTS_PER_DAY", "30"))


class JobCreateReq(BaseModel):
    title: str
    salary: str
    location: str
    job_type: str = "long_term"
    filter_tag: str = ""
    tags: str = "日结"
    description: Optional[str] = ""
    requirement: Optional[str] = ""
    cover_image: Optional[str] = ""
    # 本岗位每成功推广一单奖励的积分（B 端发布时设定）
    promotion_points: int = 0
    # Sprint 1：三轨制发岗路径
    path_type: str = "enterprise_self"
    publisher_entity_id: Optional[int] = None


class ReviewReq(BaseModel):
    application_id: int
    rating: int
    comment: str = ""


class InviteReq(BaseModel):
    application_id: int
    time: str
    address: str
    method: Optional[str] = "线下"


class ApplyReq(BaseModel):
    resume_id: Optional[str] = None


# ==========================================
# 第一部分：静态路径
# ==========================================

@router.get("/list")
async def get_jobs(
        job_type: Optional[str] = None,
        filter_tag: Optional[str] = None,
        keyword: Optional[str] = None,
        city_id: Optional[str] = None,
        district: Optional[str] = None,
        x_city_id: Optional[str] = Header(None),
        page: int = 1,
        size: int = 10,
        db: AsyncSession = Depends(get_db),
        current_user: User | None = Depends(get_optional_user)
):
    # 🚨 城市白名单改为查 cities 表（新增城市只需插数据，不再改代码）
    active_cities = (await db.execute(
        select(City.id).where(City.status == "active"))).scalars().all()
    if not active_cities:
        raise HTTPException(status_code=503, detail="城市字典未初始化")

    current_city = x_city_id or city_id or active_cities[0]
    if current_city not in active_cities:
        raise HTTPException(status_code=400, detail="当前城市暂未开放")

    query = select(Job, CooperationEntity.name).join(
        CooperationEntity, Job.merchant_id == CooperationEntity.user_id).where(
        CooperationEntity.status == "active", Job.publish_status == "active")

    query = query.where(Job.city_id == current_city)
    if current_user and current_user.role in ["merchant", "provider", "city_ops", "city_gov", "city_admin"]:
        query = query.where(Job.city_id == current_user.city_id)

    if job_type: query = query.where(Job.job_type == job_type)
    if filter_tag: query = query.where(Job.filter_tag == filter_tag)
    if keyword: query = query.where(Job.title.contains(keyword))
    # 「附近」：按企业注册地所在区/镇大范围筛选
    if district: query = query.where(Job.district.contains(district))

    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar()
    # 加热置顶的岗位排在前面（pinned_until > now），其余按发布时间倒序
    query = query.order_by(
        Job.pinned_until.is_(None),
        Job.pinned_until.desc(),
        func.coalesce(Job.refreshed_at, Job.created_at).desc(),
        Job.id.desc(),
    )
    result = await db.execute(query.offset((page - 1) * size).limit(size))

    data = []
    for job, company_name in result.all():
        data.append({
            "id": job.id, "title": job.title, "salary": job.salary, "location": job.location,
            "job_type": job.job_type, "tags": job.tags, "filter_tag": job.filter_tag,
            "company_name": company_name or "",
            "cover_image": job.cover_image or "",
            "district": job.district or "",
            "description": (job.description or "")[:60],
            "pinned_until": job.pinned_until.strftime("%Y-%m-%d %H:%M") if job.pinned_until else "",
            "created_at": job.created_at
        })
    return {"code": 0, "data": data, "total": total}


@router.get("/my-list")
async def get_my_jobs(
        db: AsyncSession = Depends(get_db),
        current_user: User = Depends(require_roles(["merchant", "provider", "hq_ops"]))
):
    m_res = await db.execute(select(CooperationEntity).where(CooperationEntity.user_id == current_user.id))
    entity = m_res.scalar_one_or_none()
    is_verified = (entity.status == "active") if entity else False
    result = await db.execute(select(Job).where(Job.merchant_id == current_user.id).order_by(Job.id.desc()))
    jobs = result.scalars().all()

    # 附带主档案路径信息（前端据此决定是否展示「合同链」入口）
    main_paths = {}
    if jobs:
        rows = (await db.execute(
            select(JobPublishPath).where(
                JobPublishPath.job_id.in_([j.id for j in jobs]),
                JobPublishPath.is_main_record == True)  # noqa: E712
        )).scalars().all()
        main_paths = {p.job_id: p for p in rows}

    data = []
    for j in jobs:
        p = main_paths.get(j.id)
        data.append({
            "id": j.id, "title": j.title, "salary": j.salary, "location": j.location,
            "job_type": j.job_type, "filter_tag": j.filter_tag, "tags": j.tags,
            "description": j.description, "requirement": j.requirement,
            "cover_image": j.cover_image or "", "district": j.district or "",
            "publish_status": j.publish_status, "risk_status": j.risk_status,
            "promotion_points": j.promotion_points,
            "headcount": j.headcount, "views": j.views,
            "pinned_until": j.pinned_until.strftime("%Y-%m-%d %H:%M") if j.pinned_until else "",
            "created_at": j.created_at,
            "main_path_type": j.main_path_type or (p.path_type if p else None),
            "main_path_id": p.id if p else None,
            "has_main_record": bool(p),
        })
    return {"code": 0, "is_verified": is_verified, "data": data}


@router.get("/received-count")
async def get_received_count(
        db: AsyncSession = Depends(get_db),
        current_user: User = Depends(require_roles(["merchant", "provider"]))
):
    # count = 全部收到过的简历数（与 /jobs/received 列表口径一致）
    # new_count = 其中尚未处理（status=1）的新简历
    base = select(func.count(JobApplication.id)).join(Job, JobApplication.job_id == Job.id).where(
        Job.merchant_id == current_user.id)
    total = (await db.execute(base)).scalar() or 0
    new_count = (await db.execute(base.where(JobApplication.status == 1))).scalar() or 0
    return {"code": 0, "data": {"count": total, "new_count": new_count}}


@router.get("/interview-count")
async def get_interview_count(
        db: AsyncSession = Depends(get_db),
        current_user: User = Depends(require_roles(["merchant", "provider"]))
):
    query = select(func.count(JobApplication.id)).join(Job, JobApplication.job_id == Job.id).where(
        Job.merchant_id == current_user.id, JobApplication.status.in_([2, 3]))
    count = (await db.execute(query)).scalar()
    return {"code": 0, "data": {"count": count}}


@router.get("/my-applications")
async def get_my_applications(
        db: AsyncSession = Depends(get_db),
        current_user: User = Depends(require_roles(["worker", "hq_ops"]))
):
    query = select(
        JobApplication, Job.id, Job.title, Job.salary, Job.location,
        Interview.interview_time, Interview.interview_address
    ).join(Job, JobApplication.job_id == Job.id).outerjoin(
        Interview, (Interview.job_id == JobApplication.job_id) & (Interview.worker_id == JobApplication.worker_id)
    ).where(
        JobApplication.worker_id == current_user.id
    ).order_by(JobApplication.id.desc())

    result = await db.execute(query)
    data = []
    for app, job_id, title, salary, location, int_time, int_addr in result.all():
        status_map = {1: "待处理", 2: "待面试", 3: "面试已同意", 4: "面试已拒绝", 5: "已录用", 6: "不合适",
                      7: "申请结单中", 8: "已完工", 9: "结单争议", 10: "已失效"}
        data.append({
            "id": app.id, "job_id": job_id, "title": title, "salary": salary, "location": location,
            "status": status_map.get(app.status),
            # 数值状态，前端进度条用（字符串状态只用于展示）
            "status_code": app.status, "reject_reason": app.reject_reason,
            "settled_points": app.settled_points,
            "interview_time": int_time,
            "interview_address": int_addr,
            "created_at": app.created_at.strftime("%m-%d %H:%M") if app.created_at else "",
            "invite_time": app.invite_time.strftime("%m-%d %H:%M") if app.invite_time else "",
            "interview_confirm_time": app.interview_confirm_time.strftime(
                "%m-%d %H:%M") if app.interview_confirm_time else "",
            "hired_time": app.hired_time.strftime("%m-%d %H:%M") if app.hired_time else "",
            "finish_time": app.finish_time.strftime("%m-%d %H:%M") if app.finish_time else ""
        })
    return {"code": 0, "data": data}


@router.get("/received")
async def get_received(
        db: AsyncSession = Depends(get_db),
        current_user: User = Depends(require_roles(["merchant", "provider"]))
):
    query = select(
        JobApplication, Job.title, Job.salary, Job.location,
        User.phone, User.nickname, User.resume_data
    ).join(Job, JobApplication.job_id == Job.id).join(
        User, JobApplication.worker_id == User.id
    ).where(Job.merchant_id == current_user.id).order_by(JobApplication.id.desc())

    result = await db.execute(query)
    data = []
    for app, title, salary, location, phone, nickname, resume_data in result.all():
        data.append({
            "id": app.id, "job_title": title, "salary": salary, "location": location,
            "worker_name": nickname, "worker_phone": phone, "status": app.status,
            "resume_data": resume_data or {},
            "created_at": app.created_at.strftime("%m-%d %H:%M") if app.created_at else "",
            "invite_time": app.invite_time.strftime("%m-%d %H:%M") if app.invite_time else "",
            "interview_confirm_time": app.interview_confirm_time.strftime(
                "%m-%d %H:%M") if app.interview_confirm_time else "",
            "hired_time": app.hired_time.strftime("%m-%d %H:%M") if app.hired_time else "",
            "finish_time": app.finish_time.strftime("%m-%d %H:%M") if app.finish_time else ""
        })
    return {"code": 0, "data": data}


@router.get("/pending-reviews")
async def get_pending_reviews(
        db: AsyncSession = Depends(get_db),
        current_user: User = Depends(require_roles(["merchant", "provider"]))
):
    query = select(JobApplication, Job.title, User.nickname).join(Job, JobApplication.job_id == Job.id).join(User,
                                                                                                             JobApplication.worker_id == User.id).outerjoin(
        Review, Review.application_id == JobApplication.id).where(
        Job.merchant_id == current_user.id, JobApplication.status.in_([7, 8]), Review.id == None
    ).order_by(JobApplication.id.desc())
    result = await db.execute(query)
    data = []
    for app, title, nickname in result.all():
        data.append({
            "application_id": app.id,
            "worker_name": nickname,
            "job_title": title,
            # phase：confirm=待商家确认完工；review=待评价
            "phase": "confirm" if app.status == 7 else "review",
            "status": app.status,
            "finish_time": app.finish_time.strftime("%m-%d %H:%M") if app.finish_time else "未知",
        })
    return {"code": 0, "data": data}


@router.post("/create")
async def create_job(req: JobCreateReq, db: AsyncSession = Depends(get_db),
                     current_user: User = Depends(require_roles(
                         ["merchant", "provider"],
                         deny_message="当前账号为求职者身份，请先完成商家认证后再发布岗位"))):
    res = await db.execute(select(CooperationEntity).where(CooperationEntity.user_id == current_user.id))
    entity = res.scalar_one_or_none()

    path_type = (req.path_type or "enterprise_self").strip()
    if path_type not in ("enterprise_self", "cert_broker", "zero_market"):
        raise HTTPException(status_code=400, detail="发岗路径类型不合法")
    # 🚨 统一规则：新增岗位一律先落草稿（不对外展示），
    #    备案通过后由 B 端在列表手动「上架」，上架时才走平台内容审核。
    initial_status = "draft"

    # 🚨 风控第一层：确定性规则（敏感词 / 联系方式 / 薪资异常 / 行业不匹配）
    industry = ""
    entity_name = ""
    entity_district = ""
    if entity:
        entity_name = entity.name or ""
        if entity.ext_info:
            industry = entity.ext_info.get("industry", "") or ""
            entity_district = entity.ext_info.get("district", "") or ""

    risk = evaluate_job(req.title, req.description, req.requirement, req.salary, industry, entity_name)

    # 推广积分：0~200，未设则 0（不参与推广结算）
    promo_points = max(0, min(int(req.promotion_points or 0), 200))

    # 命中拦截线：强制回到草稿，不允许直接上架
    if risk.decision == "blocked":
        initial_status = "draft"

    job = Job(merchant_id=current_user.id, title=req.title, salary=req.salary, location=req.location,
              job_type=req.job_type,
              filter_tag=req.filter_tag, tags=req.tags, description=req.description, requirement=req.requirement,
              publish_status=initial_status, city_id=current_user.city_id,
              cover_image=(req.cover_image or ""), district=entity_district,
              promotion_points=promo_points,
              risk_score=int(round(risk.score * 100)),
              risk_points=json.dumps(risk.to_dict(), ensure_ascii=False),
              risk_status=risk.decision,
              risk_checked_at=datetime.utcnow(),
              main_path_type=req.path_type)
    db.add(job)
    await db.flush()

    # Sprint 1：三轨制。企业直发自动成为主档案；代发路径必须由运营指定主档案后才能上架
    path = JobPublishPath(
        job_id=job.id,
        path_type=req.path_type,
        is_main_record=(req.path_type == "enterprise_self"),
        publisher_user_id=current_user.id,
        publisher_entity_id=req.publisher_entity_id or (entity.id if entity else None),
        city_id=current_user.city_id,
        status="draft",
    )
    db.add(path)
    await db.commit()
    await db.refresh(path)

    if risk.decision == "blocked":
        message = f"已保存为草稿（内容审核未通过，需修改后重新提交）：{risk.as_text()}"
    else:
        message = "已保存到草稿箱，完成备案后可在岗位管理中点击「上架」"

    return {"code": 0, "message": message, "status": initial_status,
            "job_id": job.id, "path_id": path.id, "path_type": req.path_type,
            "promotion_points": promo_points, "risk": risk.to_dict()}


# ==========================================
# 第二部分：动态路由
# ==========================================

@router.post("/apply/{job_id:int}")
async def apply_job(
        job_id: int,
        req: ApplyReq = None,
        promoter: Optional[int] = None,
        db: AsyncSession = Depends(get_db),
        current_user: User = Depends(require_roles(["worker"]))
):
    try:
        # 🚨 首次接单前置：必须完成实名 + 人脸核验
        if current_user.verify_status != "verified":
            raise HTTPException(status_code=403, detail="请先完成实名认证（含人脸核验）后再投递")

        # 🚨 岗位有效性校验：原实现可对不存在/已下架/草稿岗位投递
        job = await db.get(Job, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="岗位不存在")
        if job.publish_status != "active":
            raise HTTPException(status_code=400, detail="该岗位当前不可投递")

        exist = await db.execute(
            select(JobApplication).where(JobApplication.job_id == job_id, JobApplication.worker_id == current_user.id))
        if exist.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="您已投递过该岗位，请勿重复投递")

        # 🚨 推广归属：只有确实推广过该岗位的人才记，防止链接参数被伪造
        promoter_id = None
        if promoter and promoter != current_user.id:
            promoted = (await db.execute(
                select(JobPromotion).where(
                    JobPromotion.job_id == job_id,
                    JobPromotion.promoter_id == promoter))).scalar_one_or_none()
            if promoted:
                promoter_id = promoter

        new_app = JobApplication(
            job_id=job_id, worker_id=current_user.id,
            city_id=current_user.city_id, promoter_id=promoter_id)
        db.add(new_app)
        await db.flush()

        resume_info = f"，使用简历: {req.resume_id}" if req and req.resume_id else ""
        db.add(ApplicationLog(application_id=new_app.id, operator_type="worker", action="投递简历", detail=resume_info))
        await db.commit()
        return {"code": 0, "message": "投递成功"}
    except HTTPException as http_ex:
        raise http_ex
    except Exception as e:
        print(f"🚨 投递接口崩溃报错: {str(e)}")
        if "duplicate key" in str(e).lower() or "unique" in str(e).lower():
            raise HTTPException(status_code=400, detail="您已投递过该岗位，请勿重复投递")
        raise HTTPException(status_code=500, detail="平台服务器开小差了，请稍后重试")


@router.get("/{job_id:int}")
async def get_job_detail(
        job_id: int,
        db: AsyncSession = Depends(get_db),
        current_user: User | None = Depends(get_optional_user)
):
    job = await db.get(Job, job_id)
    if not job: raise HTTPException(status_code=404, detail="岗位不存在")

    verify_resource_city(job.city_id, current_user)

    merchant = await db.execute(select(CooperationEntity).where(CooperationEntity.user_id == job.merchant_id))
    entity = merchant.scalar_one_or_none()
    ext_info = entity.ext_info if (entity and entity.ext_info) else {}

    # 累计曝光：每次 C 端打开详情 +1（真实计数，供 B 端工作台展示）
    job.views = (job.views or 0) + 1
    await db.commit()

    return {
        "code": 0,
        "data": {
            "job": {
                "id": job.id, "title": job.title, "salary": job.salary,
                "location": job.location, "description": job.description,
                "requirement": job.requirement, "tags": job.tags,
                "cover_image": job.cover_image or "",
                "district": job.district or "",
                "filter_tag": job.filter_tag or "",
                "job_type": job.job_type,
                "created_at": job.created_at.strftime("%Y-%m-%d") if job.created_at else ""
            },
            "company": {
                "company_name": entity.name if entity else "未知",
                "intro": ext_info.get("intro", "暂无简介"),
                "industry": ext_info.get("industry", ""),
                "district": ext_info.get("district", ""),
                "address": ext_info.get("address_detail", ""),
                "cover_image": ext_info.get("cover_image", "")
            }
        }
    }


@router.put("/{job_id:int}/publish")
async def publish_draft_job(job_id: int, db: AsyncSession = Depends(get_db),
                            current_user: User = Depends(require_roles(
                                ["merchant", "provider"],
                                deny_message="当前账号为求职者身份，请先完成商家认证后再上架岗位"))):
    """上架：资质/责任链/内容三重校验。

    Sprint 1 契约：业务性退回一律 200 + status=draft + reason，不再用 403/400 报错。
    """
    ent_res = await db.execute(select(CooperationEntity).where(CooperationEntity.user_id == current_user.id))
    entity = ent_res.scalar_one_or_none()

    job = await db.get(Job, job_id)
    if not job or job.merchant_id != current_user.id:
        raise HTTPException(status_code=404, detail="岗位不存在")

    verify_resource_city(job.city_id, current_user)

    async def draft_fallback(reason: str, message: str):
        job.publish_status = "draft"
        await db.commit()
        return {"code": 0, "status": "draft", "reason": reason, "message": message}

    # 1) 资质：企业未认证或过期 → 草稿兜底（不是 403）
    if not entity or entity.status != "active":
        return await draft_fallback(
            "QUALIFICATION_EXPIRED", "已暂存草稿，完成企业备案后可上架")

    # 2) 三轨制：必须存在主档案；代发路径必须有责任链且哈希校验通过
    paths = (await db.execute(
        select(JobPublishPath).where(JobPublishPath.job_id == job.id))).scalars().all()
    main_path = next((p for p in paths if p.is_main_record), None)
    if not main_path:
        return await draft_fallback(
            "MAIN_RECORD_NOT_ASSIGNED", "已暂存草稿，待平台运营指定主发岗档案后上架")

    if main_path.path_type != "enterprise_self":
        chain = (await db.execute(
            select(ResponsibilityChain).where(
                ResponsibilityChain.publish_path_id == main_path.id))).scalar_one_or_none()
        if not chain:
            return await draft_fallback(
                "CHAIN_MISSING", "已暂存草稿，代发路径需上传红章合同链后才能上架")

        # 关键：重新拉取文件流校验真实哈希（前端传的 sha256 不可信）
        ok, detail = await verify_contract_files(chain.contract_files or [])
        recomputed = compute_chain_hash(job.id, main_path.path_type,
                                        chain.nodes or [], chain.contract_files or [])
        if not ok or recomputed != chain.chain_hash:
            chain.status = "invalid"
            job.chain_status = "invalid"
            await db.commit()
            return await draft_fallback(
                "CHAIN_HASH_MISMATCH",
                "合同材料校验未通过（文件已被替换或哈希不一致），已暂存草稿")

        chain.status = "verified"
        body = main_path.path_type
        job.chain_status = "verified"
        job.main_path_type = body

    # 3) 内容审核（AI 语义 + 规则兜底）；命中拦截 → 草稿兜底
    manual_ok = job.risk_status == "pass"
    if not manual_ok:
        audit = await audit_content(
            job.title, job.description or "", job.requirement or "", job.salary or "")
        job.risk_checked_at = datetime.utcnow()
        job.risk_points = json.dumps(audit, ensure_ascii=False)

        if audit["decision"] == "blocked":
            job.risk_status = "blocked"
            db.add(ContentAudit(
                biz_type="job", biz_id=job.id, city_id=job.city_id, title=job.title,
                decision="blocked", reason=audit.get("reason", ""),
                source=audit.get("source", "ai"), model=audit.get("model", ""),
            ))
            job.publish_status = "draft"
            await db.commit()
            return {"code": 0, "status": "draft", "reason": "CONTENT_BLOCKED",
                    "message": f"内容需调整，已暂存草稿：{audit.get('reason') or '命中平台内容规范'}"}

        job.risk_status = "pass" if audit["decision"] == "pass" else "review"
    else:
        job.risk_status = "pass"

    job.publish_status = "active"
    main_path.status = "active"
    await db.commit()

    msg = "岗位已成功上架" if job.risk_status == "pass" else "岗位已上架，内容待平台人工复核"
    return {"code": 0, "status": "active", "message": msg, "risk_status": job.risk_status,
            "path_type": main_path.path_type}


# ==========================================
# 责任链（红章合同链）
# ==========================================
class ChainSubmitReq(BaseModel):
    publish_path_id: int
    nodes: list = []
    contract_files: list = []


@router.post("/{job_id:int}/responsibility-chain")
async def submit_responsibility_chain(job_id: int, req: ChainSubmitReq,
                                      db: AsyncSession = Depends(get_db),
                                      current_user: User = Depends(require_roles(
                                          ["merchant", "provider"],
                                          deny_message="当前账号无权提交合同链"))):
    job = await db.get(Job, job_id)
    if not job or job.merchant_id != current_user.id:
        raise HTTPException(status_code=404, detail="岗位不存在")
    verify_resource_city(job.city_id, current_user)

    path = await db.get(JobPublishPath, req.publish_path_id)
    if not path or path.job_id != job.id:
        raise HTTPException(status_code=404, detail="发岗路径不存在")

    if len(req.contract_files or []) > MAX_FILES:
        raise HTTPException(status_code=400, detail=f"单据最多 {MAX_FILES} 份合同文件")
    if not req.contract_files:
        raise HTTPException(status_code=400, detail="代发路径必须上传红章合同文件")
    # 节点可由后端按路径自动补全（前端无需知道 user_id）
    nodes = req.nodes or [
        {"level": 0, "role": path.path_type, "user_id": path.publisher_user_id},
        {"level": 1, "role": "employer", "user_id": job.merchant_id},
    ]
    for n in nodes:
        lv = n.get("level")
        if not isinstance(lv, int) or lv < 0 or lv > 999:
            raise HTTPException(status_code=400, detail="节点层级 level 必须在 0~999 之间")

    exist = (await db.execute(
        select(ResponsibilityChain).where(ResponsibilityChain.publish_path_id == path.id)
    )).scalar_one_or_none()
    if exist:
        raise HTTPException(status_code=409, detail="该路径已存在责任链，请走变更流程")

    # 真实哈希：逐个下载校验，并用后端计算的哈希覆盖前端声明值
    verified_files = []
    for f in req.contract_files:
        url = f.get("url")
        if not url:
            raise HTTPException(status_code=400, detail="合同文件缺少 url")
        try:
            actual = await fetch_file_sha256(url)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"合同文件下载失败：{str(exc)[:80]}")
        declared = f.get("sha256")
        if declared and declared != actual:
            raise HTTPException(
                status_code=400,
                detail="合同文件哈希与声明不一致（文件可能已被替换）")
        verified_files.append({**f, "sha256": actual})

    chain_hash = compute_chain_hash(job.id, path.path_type, nodes, verified_files)
    chain = ResponsibilityChain(
        job_id=job.id, publish_path_id=path.id, city_id=job.city_id,
        chain_level=max((n.get("level", 0) for n in req.nodes), default=0),
        nodes=nodes, contract_files=verified_files,
        chain_hash=chain_hash, status="pending_review",
    )
    db.add(chain)
    job.chain_status = "pending_review"
    path.status = "pending_review"
    await db.commit()
    await db.refresh(chain)

    return {"code": 0, "status": "pending_review", "chain_id": chain.id,
            "chain_hash": chain_hash}


@router.get("/{job_id:int}/responsibility-chain")
async def get_responsibility_chain(job_id: int, verify: bool = False,
                                   db: AsyncSession = Depends(get_db),
                                   current_user: User = Depends(get_current_user)):
    job = await db.get(Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="岗位不存在")
    verify_resource_city(job.city_id, current_user)

    chain = (await db.execute(
        select(ResponsibilityChain).where(ResponsibilityChain.job_id == job_id)
    )).scalars().first()
    if not chain:
        raise HTTPException(status_code=404, detail="该岗位暂无责任链")

    hash_valid = None
    file_check = []
    if verify:
        ok, file_check = await verify_contract_files(chain.contract_files or [])
        recomputed = compute_chain_hash(job.id, job.main_path_type or "", chain.nodes or [],
                                        chain.contract_files or [])
        hash_valid = bool(ok and recomputed == chain.chain_hash)

    return {"code": 0, "data": {
        "chain_id": chain.id, "chain_hash": chain.chain_hash, "status": chain.status,
        "hash_valid": hash_valid, "file_check": file_check,
        "nodes": chain.nodes or [], "contract_files": chain.contract_files or [],
    }}


@router.post("/{job_id:int}/promote")
async def promote_job(job_id: int, db: AsyncSession = Depends(get_db),
                      current_user: User = Depends(get_current_user)):
    """「立即推广」：把岗位分享出去帮平台招工

    任何已登录用户都可推广（B 端服务商、C 端求职者都行），
    同一推广人对同一岗位只记一次；结单后按 PROMOTION_REWARD_POINTS 发积分。
    """
    job = await db.get(Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="岗位不存在")
    if job.publish_status != "active":
        raise HTTPException(status_code=400, detail="该岗位未上架，暂不可推广")

    verify_resource_city(job.city_id, current_user)

    existed = (await db.execute(
        select(JobPromotion).where(
            JobPromotion.job_id == job_id,
            JobPromotion.promoter_id == current_user.id))).scalar_one_or_none()

    is_new = False
    if not existed:
        db.add(JobPromotion(job_id=job_id, promoter_id=current_user.id, city_id=job.city_id))
        await db.commit()
        is_new = True

    total = (await db.execute(
        select(func.count()).select_from(JobPromotion)
        .where(JobPromotion.job_id == job_id))).scalar()

    return {"code": 0, "message": "推广链接已生成", "data": {
        "job_id": job_id,
        "promoters": total or 0,
        "is_new": is_new,
        "link": f"/#/worker/job-detail/{job_id}?promoter={current_user.id}",
    }}


@router.put("/{job_id:int}/offline")
async def offline_job(job_id: int, db: AsyncSession = Depends(get_db),
                      current_user: User = Depends(require_roles(
                          ["merchant", "provider"],
                          deny_message="当前账号为求职者身份，请先完成商家认证"))):
    """下架停招：publish_status -> stopped（不删除数据，可重新上架）"""
    job = await db.get(Job, job_id)
    if not job or job.merchant_id != current_user.id:
        raise HTTPException(status_code=404, detail="岗位不存在")
    if job.publish_status != "active":
        raise HTTPException(status_code=400, detail="只有已上架的岗位可以下架")

    job.publish_status = "stopped"
    await db.commit()
    return {"code": 0, "message": "岗位已下架停招"}


@router.put("/{job_id:int}/refresh")
async def refresh_job(job_id: int, db: AsyncSession = Depends(get_db),
                      current_user: User = Depends(require_roles(
                          ["merchant", "provider"],
                          deny_message="当前账号为求职者身份，请先完成商家认证"))):
    """刷新岗位：更新 refreshed_at，C 端列表排序靠前"""
    job = await db.get(Job, job_id)
    if not job or job.merchant_id != current_user.id:
        raise HTTPException(status_code=404, detail="岗位不存在")
    if job.publish_status != "active":
        raise HTTPException(status_code=400, detail="只有已上架的岗位可以刷新")

    job.refreshed_at = datetime.utcnow()
    await db.commit()
    return {"code": 0, "message": "刷新成功，岗位排序已提升"}


@router.delete("/{job_id:int}")
async def delete_job(job_id: int, db: AsyncSession = Depends(get_db),
                     current_user: User = Depends(require_roles(
                         ["merchant", "provider"],
                         deny_message="当前账号为求职者身份，请先完成商家认证"))):
    """删除岗位：仅草稿且无人投递时允许"""
    job = await db.get(Job, job_id)
    if not job or job.merchant_id != current_user.id:
        raise HTTPException(status_code=404, detail="岗位不存在")
    if job.publish_status != "draft":
        raise HTTPException(status_code=400, detail="只有草稿岗位可以删除，已上架的请先下架")

    applied = (await db.execute(
        select(func.count()).select_from(JobApplication)
        .where(JobApplication.job_id == job_id))).scalar() or 0
    if applied > 0:
        raise HTTPException(status_code=400, detail=f"该岗位已有 {applied} 条投递，不能删除")

    await db.delete(job)
    await db.commit()
    return {"code": 0, "message": "岗位已删除"}


@router.post("/{job_id:int}/boost")
async def boost_job(job_id: int, days: int = 7, db: AsyncSession = Depends(get_db),
                    current_user: User = Depends(require_roles(
                        ["merchant", "provider"],
                        deny_message="当前账号为求职者身份，请先完成商家认证"))):
    """加热置顶：按天从企业推广余额扣费，C 端列表排到最前"""
    job = await db.get(Job, job_id)
    if not job or job.merchant_id != current_user.id:
        raise HTTPException(status_code=404, detail="岗位不存在")
    if job.publish_status != "active":
        raise HTTPException(status_code=400, detail="请先上架岗位后再加热")

    days = max(1, min(int(days or 7), 30))
    cost = BOOST_POINTS_PER_DAY * days

    entity = (await db.execute(
        select(CooperationEntity).where(CooperationEntity.user_id == current_user.id)
    )).scalar_one_or_none()
    if not entity:
        raise HTTPException(status_code=404, detail="企业档案不存在")

    balance = entity.promotion_balance or 0
    if balance < cost:
        raise HTTPException(
            status_code=400,
            detail=f"推广余额不足：需要 {cost} 分，当前 {int(balance)} 分，请联系运营充值",
        )

    entity.promotion_balance = balance - cost

    now = datetime.utcnow()
    base = job.pinned_until if (job.pinned_until and job.pinned_until > now) else now
    job.pinned_until = base + timedelta(days=days)

    db.add(Notification(
        user_id=current_user.id,
        title="岗位已加热置顶",
        content=f"【{job.title}】已置顶 {days} 天，消耗 {cost} 推广积分，"
                f"当前余额 {int(entity.promotion_balance)} 分。",
    ))
    await db.commit()

    return {"code": 0, "message": f"已加热置顶 {days} 天", "data": {
        "pinned_until": job.pinned_until.strftime("%Y-%m-%d %H:%M"),
        "cost": cost,
        "promotion_balance": int(entity.promotion_balance),
    }}


@router.put("/application/{app_id:int}")
async def update_app_status(app_id: int, status: int, reason: str = "", db: AsyncSession = Depends(get_db),
                            current_user: User = Depends(require_roles(["merchant", "provider"]))):
    app = await db.get(JobApplication, app_id)
    if not app: raise HTTPException(status_code=404, detail="不存在")

    # 🚨 归属校验：只能操作自己企业的单据（原实现可跨租户改任意工单）
    job = await db.get(Job, app.job_id)
    if not job or job.merchant_id != current_user.id:
        raise HTTPException(status_code=403, detail="越权拦截：无权操作该单据")

    # 🚨 白名单：本接口只负责「录用 / 初筛拒绝」，其余状态走专用接口
    if status not in (5, 6):
        raise HTTPException(status_code=400, detail="该接口仅允许设置 5(录用) 或 6(不合适)")

    # 🚨 终态保护：已完工/争议/失效的单据不可再回流
    if app.status in (8, 9, 10):
        raise HTTPException(status_code=400, detail="单据已结束，不可再变更状态")

    app.status = status
    if status == 5:
        app.hired_time = datetime.utcnow()
        db.add(ApplicationLog(application_id=app.id, operator_type="merchant", action="确认录用"))
    if status == 6 and reason:
        app.reject_reason = reason
        db.add(ApplicationLog(application_id=app.id, operator_type="merchant", action="初筛拒绝", detail=reason))
    await db.commit()
    return {"code": 0, "message": "操作成功"}


@router.put("/application/{app_id:int}/finish")
async def apply_finish(app_id: int, photo_url: str = "", db: AsyncSession = Depends(get_db),
                       current_user: User = Depends(require_roles(["worker"]))):
    app = await db.get(JobApplication, app_id)
    if not app or app.worker_id != current_user.id: raise HTTPException(status_code=404, detail="记录不存在")

    # 🚨 状态前置：必须已被录用(5)才能申请完工，防止投递后直接跳结单
    if app.status != 5:
        raise HTTPException(status_code=400, detail="当前状态不可申请完工（需先被录用）")

    app.status = 7
    app.finish_time = datetime.utcnow()
    app.evidence_photo = photo_url

    job = await db.get(Job, app.job_id)
    db.add(Notification(user_id=job.merchant_id, title="收到完工结单申请",
                        content=f"求职者申请对【{job.title}】完工，请及时确认。"))
    db.add(ApplicationLog(application_id=app.id, operator_type="worker", action="申请完工", evidence_photo=photo_url))
    await db.commit()
    return {"code": 0, "message": "已提交完工申请"}


@router.put("/application/{app_id:int}/confirm-finish")
async def confirm_finish(app_id: int, db: AsyncSession = Depends(get_db),
                         current_user: User = Depends(require_roles(["merchant", "provider"]))):
    app = await db.get(JobApplication, app_id)
    if not app: raise HTTPException(status_code=404, detail="记录不存在")

    # 🚨 修复：防止重复确认
    if app.status == 8:
        return {"code": 0, "message": "订单已确认完工"}

    job = await db.get(Job, app.job_id)
    if not job or job.merchant_id != current_user.id:
        raise HTTPException(status_code=403, detail="越权拦截：无权操作该单据")
    if app.status != 7:
        raise HTTPException(status_code=400, detail="单据当前状态不可确认")

    reward_points = 50
    app.status = 8
    app.settled_points = reward_points
    worker = await db.get(User, app.worker_id)
    worker.total_points += reward_points

    # 🚨 修复：写入积分流水（补 city_id，否则跨城对账失真）
    db.add(PointTransaction(
        user_id=worker.id, city_id=job.city_id, amount=reward_points,
        balance_after=worker.total_points,
        biz_type="order_settle", ref_no=f"settle_{app.id}", order_id=str(app.id),
        remark=f"订单【{job.title}】完工结算"
    ))

    # 🚨 推广奖励：结单时给推广人发积分（一单一次）
    await award_promotion(db, app, job)

    db.add(Notification(user_id=app.worker_id, title="完工结单已确认",
                        content=f"企业已确认完工，{reward_points}积分已到账！"))
    db.add(ApplicationLog(application_id=app.id, operator_type="merchant", action="确认完工",
                          detail=f"发放{reward_points}积分"))
    await db.commit()
    return {"code": 0, "message": "已确认完工并发放积分"}


@router.put("/application/{app_id:int}/reject-finish")
async def reject_finish(app_id: int, reason: str, db: AsyncSession = Depends(get_db),
                        current_user: User = Depends(require_roles(["merchant", "provider"]))):
    app = await db.get(JobApplication, app_id)
    if not app: raise HTTPException(status_code=404, detail="记录不存在")
    job = await db.get(Job, app.job_id)
    if not job or job.merchant_id != current_user.id:
        raise HTTPException(status_code=403, detail="越权拦截：无权操作该单据")
    if app.status != 7:
        raise HTTPException(status_code=400, detail="单据当前状态不可驳回")
    app.status = 9
    db.add(
        Notification(user_id=app.worker_id, title="结单申请被驳回", content=f"企业拒绝了您的结单申请，原因：{reason}。"))
    db.add(ApplicationLog(application_id=app.id, operator_type="merchant", action="驳回结单", detail=reason))
    await db.commit()
    return {"code": 0, "message": "已驳回结单申请"}


@router.post("/review")
async def submit_review(req: ReviewReq, db: AsyncSession = Depends(get_db),
                        current_user: User = Depends(require_roles(["merchant", "provider"]))):
    app = await db.get(JobApplication, req.application_id)
    if not app: raise HTTPException(status_code=404, detail="记录不存在")

    # 🚨 归属校验：原实现可对任意企业的单据提交评价
    job = await db.get(Job, app.job_id)
    if not job or job.merchant_id != current_user.id:
        raise HTTPException(status_code=403, detail="越权拦截：无权评价该单据")

    # 🚨 只有已完工的单据可评价
    if app.status != 8:
        raise HTTPException(status_code=400, detail="单据尚未完工，暂不可评价")

    # 🚨 修复：防止重复评价
    exist_review = await db.execute(select(Review).where(Review.application_id == req.application_id))
    if exist_review.scalar_one_or_none():
        return {"code": 0, "message": "已评价过"}

    db.add(Review(application_id=req.application_id, merchant_id=current_user.id, worker_id=app.worker_id,
                  rating=req.rating, comment=req.comment))
    await db.commit()
    return {"code": 0, "message": "评价提交成功"}


@router.post("/interview/invite")
async def invite_interview(req: InviteReq, db: AsyncSession = Depends(get_db),
                           current_user: User = Depends(require_roles(["merchant", "provider"]))):
    app = await db.get(JobApplication, req.application_id)
    if not app: raise HTTPException(status_code=404, detail="记录不存在")

    # 🚨 归属校验：原实现可对任意企业的投递发起面试邀请
    job = await db.get(Job, app.job_id)
    if not job or job.merchant_id != current_user.id:
        raise HTTPException(status_code=403, detail="越权拦截：无权操作该单据")

    # 🚨 状态前置：只有待处理/待面试的投递可以邀面试
    if app.status not in (1, 2):
        raise HTTPException(status_code=400, detail="当前状态不可发起面试邀请")

    app.status = 2
    app.invite_time = datetime.utcnow()

    db.add(Interview(job_id=app.job_id, merchant_id=current_user.id, worker_id=app.worker_id, interview_time=req.time,
                     interview_address=req.address, method=req.method))
    db.add(Notification(user_id=app.worker_id, title="收到面试邀请",
                        content=f"企业邀请您参加面试。时间：{req.time}，地点：{req.address}。"))
    db.add(ApplicationLog(application_id=app.id, operator_type="merchant", action="邀面试",
                          detail=f"时间：{req.time}，地点：{req.address}"))
    await db.commit()
    return {"code": 0, "message": "面试邀请已发送"}


@router.put("/interview/{app_id:int}/reply")
async def reply_interview(app_id: int, accept: bool, db: AsyncSession = Depends(get_db),
                          current_user: User = Depends(require_roles(["worker"]))):
    app = await db.get(JobApplication, app_id)
    if not app or app.worker_id != current_user.id: raise HTTPException(status_code=404, detail="记录不存在")
    app.status = 3 if accept else 4
    app.interview_confirm_time = datetime.utcnow()

    action_text = "同意面试" if accept else "拒绝面试"
    db.add(ApplicationLog(application_id=app.id, operator_type="worker", action=action_text))
    await db.commit()
    return {"code": 0, "message": "回复成功"}


@router.get("/timeline/{app_id:int}")
async def get_timeline(app_id: int, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    app = await db.get(JobApplication, app_id)
    if not app: raise HTTPException(status_code=404, detail="记录不存在")
    job = await db.get(Job, app.job_id)

    is_merchant = (job.merchant_id == current_user.id)
    is_worker = (app.worker_id == current_user.id)
    if not (is_merchant or is_worker) and not current_user.role.startswith("hq_"):
        raise HTTPException(status_code=403, detail="无权查看该订单记录")

    query = select(ApplicationLog).where(ApplicationLog.application_id == app_id).order_by(ApplicationLog.id.asc())
    result = await db.execute(query)
    return {"code": 0, "data": result.scalars().all()}