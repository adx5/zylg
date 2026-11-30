# backend/routers/h5.py —— H5 独立工程（赚零花）专用接口占位
#
# 说明：H5 为独立仓库独立部署，主后端只开放 /api/h5/* 命名空间。
# Sprint 2 实现：AccessTicket 校验、电子签约、广告 JSBridge 回调、积分发放。
from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/h5", tags=["h5"])

H5_ENABLED = False  # Sprint 2 打开


@router.post("/auth")
async def h5_auth():
    """用 App 注入的一次性 AccessTicket 换取 H5 短期会话（Sprint 2 实现）"""
    if not H5_ENABLED:
        raise HTTPException(status_code=501, detail="H5 频道尚未开放")
    return {"code": 0, "data": {"ready": False}}


@router.get("/tasks")
async def h5_tasks():
    """H5 任务列表（看广告得积分），频控：单日 500 分 / 10 次（Sprint 2 实现）"""
    if not H5_ENABLED:
        raise HTTPException(status_code=501, detail="H5 频道尚未开放")
    return {"code": 0, "data": {"items": [], "ready": False}}
