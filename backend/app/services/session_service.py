# backend/app/services/session_service.py
"""会话服务：会话持久化与查询。

安全要点：所有读写均以 user_id 作为过滤条件（**所有权校验**），
避免通过猜测 session_id 读取或删除他人对话（IDOR）。
"""
import json

from sqlalchemy import text

from app.services.storage import db


class SessionService:
    def save(self, session_id: str, user_id: str, title: str, messages: list) -> None:
        """按 id 幂等写入：存在则更新（同一会话重复保存不产生脏数据）。"""
        session = db.get_session()
        try:
            session.execute(
                text("""
                    INSERT INTO chat_sessions (id, user_id, title, messages, updated_at)
                    VALUES (:id, :uid, :title, CAST(:messages AS jsonb), NOW())
                    ON CONFLICT (id) DO UPDATE SET
                        title = EXCLUDED.title,
                        messages = EXCLUDED.messages,
                        updated_at = NOW()
                    WHERE chat_sessions.user_id = EXCLUDED.user_id
                """),
                {
                    "id": session_id,
                    "uid": user_id,
                    "title": (title or "新对话")[:255],
                    "messages": json.dumps(messages or [], ensure_ascii=False),
                },
            )
            session.commit()
        finally:
            session.close()

    def list_for_user(self, user_id: str, limit: int = 100) -> list[dict]:
        """列表不返回消息体，减少传输量。"""
        session = db.get_session()
        try:
            rows = session.execute(
                text("""
                    SELECT id, title, created_at, updated_at
                    FROM chat_sessions
                    WHERE user_id = :uid
                    ORDER BY updated_at DESC LIMIT :lim
                """),
                {"uid": user_id, "lim": limit},
            ).fetchall()
        finally:
            session.close()

        return [
            {
                "id": r._mapping["id"],
                "title": r._mapping["title"],
                "created_at": str(r._mapping["created_at"]),
                "updated_at": str(r._mapping["updated_at"]),
            }
            for r in rows
        ]

    def get(self, session_id: str, user_id: str) -> dict | None:
        session = db.get_session()
        try:
            row = session.execute(
                text("""
                    SELECT id, title, messages, created_at, updated_at
                    FROM chat_sessions
                    WHERE id = :id AND user_id = :uid
                """),
                {"id": session_id, "uid": user_id},
            ).first()
        finally:
            session.close()

        if row is None:
            return None
        m = row._mapping
        return {
            "id": m["id"],
            "title": m["title"],
            "messages": m["messages"] or [],
            "created_at": str(m["created_at"]),
            "updated_at": str(m["updated_at"]),
        }

    def delete(self, session_id: str, user_id: str) -> bool:
        session = db.get_session()
        try:
            result = session.execute(
                text("DELETE FROM chat_sessions WHERE id = :id AND user_id = :uid"),
                {"id": session_id, "uid": user_id},
            )
            session.commit()
            return (result.rowcount or 0) > 0
        finally:
            session.close()


session_service = SessionService()
