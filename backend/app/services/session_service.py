# backend/app/services/session_service.py
"""会话服务：会话持久化与查询。

安全要点：所有读写均以 user_id 作为过滤条件（**所有权校验**），
避免通过猜测 session_id 读取或删除他人对话（IDOR）。

实现要点：保存采用「先 UPDATE，未命中再 INSERT」的应用层 UPSERT，
两侧条件都带 user_id，既保证幂等又不覆盖他人会话，且不依赖数据库方言特性。
"""
import json

from sqlalchemy import text

from app.services.storage import db, json_param


class SessionService:
    def save(self, session_id: str, user_id: str, title: str, messages: list) -> None:
        params = {
            "id": session_id,
            "uid": user_id,
            "title": (title or "新对话")[:255],
            "messages": json.dumps(messages or [], ensure_ascii=False),
        }
        session = db.get_session()
        try:
            updated = (
                session.execute(
                    text(f"""
                        UPDATE chat_sessions
                        SET title = :title,
                            messages = {json_param(":messages")},
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id = :id AND user_id = :uid
                    """),
                    params,
                ).rowcount
                or 0
            )

            if updated == 0:
                owner = session.execute(
                    text("SELECT user_id FROM chat_sessions WHERE id = :id"),
                    {"id": session_id},
                ).first()
                if owner is not None:
                    # 该 id 已被他人占用：不覆盖，也不报错暴露存在性
                    session.commit()
                    return
                session.execute(
                    text(f"""
                        INSERT INTO chat_sessions
                            (id, user_id, title, messages, created_at, updated_at)
                        VALUES
                            (:id, :uid, :title, {json_param(":messages")},
                             CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                    """),
                    params,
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
                "id": row._mapping["id"],
                "title": row._mapping["title"],
                "created_at": str(row._mapping["created_at"]),
                "updated_at": str(row._mapping["updated_at"]),
            }
            for row in rows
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
        messages = m["messages"]
        if isinstance(messages, str):
            try:
                messages = json.loads(messages)
            except (TypeError, ValueError):
                messages = []
        return {
            "id": m["id"],
            "title": m["title"],
            "messages": messages or [],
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
