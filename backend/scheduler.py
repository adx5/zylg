# backend/scheduler.py (APScheduler 定时任务：带 Redis 分布式锁、积分流水、绝对幂等)
import os
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from datetime import datetime, timedelta
from sqlalchemy import select, update, text
from sqlalchemy.exc import IntegrityError
from database import AsyncSessionLocal, engine, redis_client
from models import JobApplication, ApplicationLog, Notification, User, Job, PointTransaction
from services.promotion import award_promotion

scheduler = AsyncIOScheduler()

# 超时自动结单发放积分
REWARD_POINTS = 50


async def auto_finish_jobs(force: bool = False):
    """超时自动结单。

    force=True 时忽略 AUTO_FINISH_HOURS 开关（仅供管理端手动触发做验证）。
    返回统计，便于接口回显与测试断言。
    """
    # 🚨 分布式锁：优先 Redis；Redis 未配置/不可用时降级为 PostgreSQL 咨询锁，
    #    保证多实例部署下同一时刻只有一个进程在跑（单机也能正常工作）。
    # 72 小时不写死，读取环境变量，如果未配置（默认0）则不执行
    timeout_hours_str = os.environ.get("AUTO_FINISH_HOURS", "0")
    if timeout_hours_str == "0" and not force:
        return {"processed": 0, "credited": 0, "skipped": 0, "error": "disabled"}
    timeout_hours = int(timeout_hours_str) if timeout_hours_str != "0" else 0

    stats = {"processed": 0, "credited": 0, "skipped": 0, "error": "", "lock": ""}

    lock_key = "scheduler:auto_finish_jobs"
    redis_available = False
    if redis_client:
        try:
            is_locked = await redis_client.set(lock_key, "1", ex=60, nx=True)
            if not is_locked:
                stats["error"] = "locked"
                return stats
            redis_available = True
            stats["lock"] = "redis"
        except Exception as e:
            print(f"🚨 [ALERT] Redis 锁异常，降级为 PG 咨询锁: {e}")
            redis_available = False

    # PG 咨询锁的 key（固定值，全平台同一把锁）
    PG_LOCK_ID = 918273645
    lock_conn = None

    try:
        if not redis_available:
            # 用独立连接持锁：session 关闭会还池导致锁不释放，必须单独管理
            lock_conn = await engine.connect()
            got = (await lock_conn.execute(text("select pg_try_advisory_lock(:k)"), {"k": PG_LOCK_ID})).scalar()
            if not got:
                stats["error"] = "locked"
                await lock_conn.close()
                lock_conn = None
                return stats
            stats["lock"] = "postgres_advisory"

        async with AsyncSessionLocal() as db:
            timeout_time = datetime.utcnow() - timedelta(hours=timeout_hours)

            query = select(JobApplication).where(
                JobApplication.status == 7,
                JobApplication.updated_at <= timeout_time
            )
            result = await db.execute(query)
            expired_apps = result.scalars().all()

            for app in expired_apps:
                stats["processed"] += 1
                try:
                    # 🚨 修复：每笔工单独立 SAVEPOINT。
                    # 原实现遇到 IntegrityError 时对整个 session 调用 rollback()，
                    # 会把本轮已经处理好的其它工单流水一并回滚掉。
                    async with db.begin_nested():
                        # 条件更新，确保在扫描和更新瞬间 B 端没正好点确认
                        stmt = update(JobApplication).where(
                            JobApplication.id == app.id,
                            JobApplication.status == 7
                        ).values(
                            status=8,
                            settled_points=REWARD_POINTS,
                            finish_time=datetime.utcnow()
                        )

                        res = await db.execute(stmt)
                        if res.rowcount == 0:
                            stats["skipped"] += 1
                            continue

                        # 补空值兜底
                        worker = await db.get(User, app.worker_id)
                        job = await db.get(Job, app.job_id)
                        if not worker or not job:
                            stats["skipped"] += 1
                            continue

                        ref_no = f"auto_settle:{app.id}"  # 幂等键
                        new_balance = (worker.total_points or 0) + REWARD_POINTS
                        worker.total_points = new_balance

                        db.add(PointTransaction(
                            user_id=worker.id, city_id=worker.city_id,
                            amount=REWARD_POINTS, balance_after=new_balance,
                            biz_type="auto_settle", ref_no=ref_no,
                            operator_id=0, remark="超时自动结单发放"
                        ))
                        # 唯一键冲突在这里抛出（说明该单已发过积分）
                        await db.flush()
                        stats["credited"] += 1

                        db.add(ApplicationLog(
                            application_id=app.id, operator_type="system",
                            action="超时自动结单",
                            detail=f"任务ID:auto_finish, 超时阈值:{timeout_hours}h, 原状态:7, 新状态:8, 积分流水号:{ref_no}"
                        ))

                        # 🚨 推广奖励：系统结单同样要给推广人发积分
                        await award_promotion(db, app, job)
                        db.add(Notification(
                            user_id=job.merchant_id, title="系统已自动结单",
                            content=f"岗位【{job.title}】超时未确认，系统已自动完工。"
                        ))
                        db.add(Notification(
                            user_id=worker.id, title="结单完成(系统自动)",
                            content=f"您对【{job.title}】的结单申请已超时自动确认，{REWARD_POINTS}积分已到账。"
                        ))
                except IntegrityError:
                    # 该单已发过积分，跳过；savepoint 已回滚，不影响本轮其它工单
                    stats["skipped"] += 1
                    continue

            await db.commit()
    except Exception as e:
        print(f"🚨 [ALERT] 定时任务执行异常: {e}")
        stats["error"] = str(e)
    finally:
        if redis_available:
            try:
                await redis_client.delete(lock_key)
            except Exception:
                pass
        if lock_conn is not None:
            try:
                await lock_conn.execute(text("select pg_advisory_unlock(:k)"), {"k": PG_LOCK_ID})
                await lock_conn.commit()
            except Exception:
                pass
            finally:
                await lock_conn.close()

    return stats


def start_scheduler():
    # 如果业务配置了生效时间才启动，否则一直挂起
    if os.environ.get("AUTO_FINISH_HOURS", "0") != "0":
        scheduler.add_job(auto_finish_jobs, IntervalTrigger(hours=1))
        scheduler.start()
        print(f"✅ 超时自动结单定时任务已启动（阈值 {os.environ.get('AUTO_FINISH_HOURS')} 小时）")
    else:
        print("ℹ️ AUTO_FINISH_HOURS 未配置，定时任务不启动（配置后即可开启 B 端超时自动结单）")


def shutdown_scheduler():
    if scheduler.running:
        scheduler.shutdown()
