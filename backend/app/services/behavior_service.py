# backend/app/services/behavior_service.py
"""用户行为埋点。

设计取舍（安全）：只记录**行为元数据**（谁 / 何时 / 做了什么 / 来源 IP），
不落对话原文，避免把敏感内容写进审计日志。
埋点为 best-effort：失败不得影响主业务流程。
"""
import json
import logging

from sqlalchemy import text

from app.services.storage import db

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
                    text("""
                        INSERT INTO user_behavior_logs (user_id, action, detail, ip)
                        VALUES (:uid, :action, CAST(:detail AS jsonb), :ip)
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
                "id": r._mapping["id"],
                "user_id": r._mapping["user_id"],
                "action": r._mapping["action"],
                "detail": r._mapping["detail"],
                "ip": r._mapping["ip"],
                "created_at": str(r._mapping["created_at"]),
            }
            for r in rows
        ]


behavior_service = BehaviorService()
