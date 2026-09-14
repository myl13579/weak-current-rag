# backend/app/services/behavior_service.py
"""用户行为埋点。

设计取舍（安全）：只记录**行为元数据**（谁 / 何时 / 做了什么 / 来源 IP），
不落对话原文，避免把敏感内容写进审计日志。
埋点为 best-effort：失败不得影响主业务流程。
"""
import json
import logging

from sqlalchemy import text

from app.services.storage import db, json_param, to_iso

logger = logging.getLogger(__name__)


class BehaviorService:
    def log(
        self,
        user_id: str | None,
        action: str,
        detail: dict | None = None,
        ip: str | None = None,
    ) -> None:
        try:
            session = db.get_session()
            try:
                session.execute(
                    text(f"""
                        INSERT INTO user_behavior_logs (user_id, action, detail, ip)
                        VALUES (:uid, :action, {json_param(":detail")}, :ip)
                    """),
                    {
                        "uid": user_id,
                        "action": action,
                        "detail": json.dumps(detail or {}, ensure_ascii=False),
                        "ip": ip,
                    },
                )
                session.commit()
            finally:
                session.close()
        except Exception:  # noqa: BLE001
            logger.warning("行为埋点写入失败 action=%s user=%s", action, user_id, exc_info=True)

    def recent(self, limit: int = 100, user_id: str | None = None) -> list[dict]:
        session = db.get_session()
        try:
            if user_id:
                rows = session.execute(
                    text("""
                        SELECT id, user_id, action, detail, ip, created_at
                        FROM user_behavior_logs
                        WHERE user_id = :uid
                        ORDER BY created_at DESC LIMIT :lim
                    """),
                    {"uid": user_id, "lim": limit},
                ).fetchall()
            else:
                rows = session.execute(
                    text("""
                        SELECT id, user_id, action, detail, ip, created_at
                        FROM user_behavior_logs
                        ORDER BY created_at DESC LIMIT :lim
                    """),
                    {"lim": limit},
                ).fetchall()
        finally:
            session.close()

        return [
            {
                "id": row._mapping["id"],
                "user_id": row._mapping["user_id"],
                "action": row._mapping["action"],
                "detail": _parse_detail(row._mapping["detail"]),
                "ip": row._mapping["ip"],
                "created_at": to_iso(row._mapping["created_at"]),
            }
            for row in rows
        ]


def _parse_detail(value):
    """SQLite 存 TEXT，PG 由驱动直接返回 dict —— 统一为 dict。"""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return {}
    return value or {}


behavior_service = BehaviorService()
