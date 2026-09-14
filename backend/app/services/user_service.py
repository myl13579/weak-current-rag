# backend/app/services/user_service.py
"""用户服务：注册、认证、资料维护。

安全要点：
- 密码使用原生 bcrypt(rounds=12) 存储，永不落明文。
- 用户名不存在时仍执行一次哈希校验，避免通过响应耗时枚举用户名。
- 注册接口不接受 role 参数（防提权）；管理员由 `scripts/create_admin.py` 引导创建。
"""
import uuid

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.middleware.auth import VALID_ROLES, hash_password, verify_password
from app.services.storage import db, to_iso

USERNAME_MIN_LEN = 3
PASSWORD_MIN_LEN = 8

_dummy_hash: str | None = None


def _get_dummy_hash() -> str:
    """惰性生成用于恒定耗时的假哈希（避免每次登录都重新计算 salt）。"""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_password("timing-attack-mitigation")
    return _dummy_hash


class UserService:
    def create_user(
        self,
        username: str,
        password: str,
        role: str = "user",
        nickname: str | None = None,
    ) -> dict:
        username = (username or "").strip()
        if len(username) < USERNAME_MIN_LEN:
            raise ValueError(f"用户名至少 {USERNAME_MIN_LEN} 个字符")
        if len(password or "") < PASSWORD_MIN_LEN:
            raise ValueError(f"密码至少 {PASSWORD_MIN_LEN} 个字符")
        if role not in VALID_ROLES:
            role = "user"

        user_id = uuid.uuid4().hex[:16]
        session = db.get_session()
        try:
            exists = session.execute(
                text("SELECT 1 FROM users WHERE username = :u"), {"u": username}
            ).first()
            if exists:
                raise ValueError("用户名已存在")

            try:
                session.execute(
                    text("""
                        INSERT INTO users
                            (id, username, password_hash, role, nickname,
                             password_changed_at)
                        VALUES
                            (:id, :username, :ph, :role, :nickname,
                             CURRENT_TIMESTAMP)
                    """),
                    {
                        "id": user_id,
                        "username": username,
                        "ph": hash_password(password),
                        "role": role,
                        "nickname": nickname or username,
                    },
                )
                session.commit()
            except IntegrityError as exc:
                # 上面的存在性检查与 INSERT 之间存在竞态：并发同名注册会由
                # UNIQUE 约束拦下。原实现未捕获，最终以 500 返回给用户（P2-7）
                session.rollback()
                raise ValueError("用户名已存在") from exc
        finally:
            session.close()

        return {
            "id": user_id,
            "username": username,
            "role": role,
            "nickname": nickname or username,
            "avatar_key": None,
        }

    def authenticate(self, username: str, password: str) -> dict | None:
        session = db.get_session()
        try:
            row = session.execute(
                text("""
                    SELECT id, username, password_hash, role, nickname, avatar_key
                    FROM users WHERE username = :u
                """),
                {"u": (username or "").strip()},
            ).first()
        finally:
            session.close()

        if row is None:
            verify_password(password or "", _get_dummy_hash())  # 恒定耗时
            return None
        if not verify_password(password or "", row._mapping["password_hash"]):
            return None
        return self._to_public(row)

    def get_auth_state(self, user_id: str) -> dict | None:
        """鉴权用状态：主体是否存在、当前角色、最近改密时间。

        刻意不复用 `_to_public()`：`password_changed_at` 不应对外暴露
        （等于告诉别人何时改的密码），且 `_to_public()` 的字段集属于接口契约、
        会随 DTO 演进，不适合承载鉴权内部字段。
        """
        session = db.get_session()
        try:
            row = session.execute(
                text("SELECT id, role, password_changed_at FROM users WHERE id = :i"),
                {"i": user_id},
            ).first()
        finally:
            session.close()

        if row is None:
            return None
        m = row._mapping
        return {
            "id": m["id"],
            "role": m["role"],
            "password_changed_at": m["password_changed_at"],
        }

    def get_by_id(self, user_id: str) -> dict | None:
        session = db.get_session()
        try:
            row = session.execute(
                text("""
                    SELECT id, username, password_hash, role, nickname, avatar_key
                    FROM users WHERE id = :i
                """),
                {"i": user_id},
            ).first()
        finally:
            session.close()
        return self._to_public(row) if row else None

    def update_profile(
        self,
        user_id: str,
        nickname: str | None = None,
        password: str | None = None,
        avatar_key: str | None = None,
    ) -> dict:
        fields: list[str] = []
        params: dict = {"i": user_id}

        if nickname is not None:
            fields.append("nickname = :nickname")
            params["nickname"] = nickname[:64]
        if avatar_key is not None:
            fields.append("avatar_key = :avatar")
            params["avatar"] = avatar_key
        if password:
            if len(password) < PASSWORD_MIN_LEN:
                raise ValueError(f"密码至少 {PASSWORD_MIN_LEN} 个字符")
            fields.append("password_hash = :ph")
            params["ph"] = hash_password(password)
            # 记录改密时间：使改密前签发的令牌立即失效（见 middleware/auth.py），
            # 否则旧令牌在有效期内（默认 30 分钟）仍可用，泄露场景无法止损
            fields.append("password_changed_at = CURRENT_TIMESTAMP")

        if not fields:
            return self.get_by_id(user_id) or {}

        session = db.get_session()
        try:
            session.execute(
                text(f"UPDATE users SET {', '.join(fields)} WHERE id = :i"), params
            )
            session.commit()
        finally:
            session.close()
        return self.get_by_id(user_id) or {}

    def list_users(self) -> list[dict]:
        """用户列表（含会话数，作为活跃度参考）。"""
        session = db.get_session()
        try:
            rows = session.execute(
                text("""
                    SELECT u.id, u.username, u.role, u.nickname, u.created_at,
                           (SELECT COUNT(*) FROM chat_sessions s
                            WHERE s.user_id = u.id) AS session_count
                    FROM users u
                    ORDER BY u.created_at DESC
                """)
            ).fetchall()
        finally:
            session.close()

        return [
            {
                "id": r._mapping["id"],
                "username": r._mapping["username"],
                "role": r._mapping["role"],
                "nickname": r._mapping["nickname"],
                "created_at": to_iso(r._mapping["created_at"]),
                "session_count": r._mapping["session_count"],
            }
            for r in rows
        ]

    @staticmethod
    def _to_public(row) -> dict:
        m = row._mapping
        return {
            "id": m["id"],
            "username": m["username"],
            "role": m["role"],
            "nickname": m["nickname"],
            "avatar_key": m["avatar_key"],
        }


user_service = UserService()
