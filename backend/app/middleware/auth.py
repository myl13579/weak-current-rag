# backend/app/middleware/auth.py
"""JWT 认证、密码哈希与集中式角色授权。

安全要点：
- C2 修复：`verify_token` 无凭证时抛 401，不再返回 None（原实现导致鉴权被静默绕过）。
- 角色校验集中在 `require_role`，各接口不自行判断 role，便于后续扩展为 RBAC 表。
- 密码哈希使用原生 bcrypt（rounds=12）。原 passlib 方案与 bcrypt>=4.1 不兼容
  （passlib 1.7.4 读取已移除的 `bcrypt.__about__`，且触发 72 字节报错），故弃用。
"""
import bcrypt
from datetime import datetime, timedelta, timezone
from typing import Callable

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt

from app.config.settings import settings

security = HTTPBearer(auto_error=False)

VALID_ROLES = ("admin", "user")
BCRYPT_ROUNDS = 12
MAX_PASSWORD_BYTES = 72  # bcrypt 硬限制


def hash_password(password: str) -> str:
    """生成 bcrypt 哈希。超长密码直接拒绝，避免静默截断带来的歧义。"""
    raw = password.encode("utf-8")
    if len(raw) > MAX_PASSWORD_BYTES:
        raise ValueError(f"密码长度不得超过 {MAX_PASSWORD_BYTES} 字节")
    return bcrypt.hashpw(raw, bcrypt.gensalt(rounds=BCRYPT_ROUNDS)).decode("utf-8")


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    """签发 JWT。调用方必须携带非空 sub 声明（M7 修复：强制主体绑定）。

    显式写入 `iat`（python-jose 不会自动添加）：`_assert_subject_matches_db`
    需要用它判断令牌是否早于最近一次改密，从而让改密立即吊销旧令牌。
    """
    subject = str(data.get("sub") or "").strip()
    if not subject:
        raise ValueError("JWT 签发必须包含非空 sub 声明")
    to_encode = data.copy()
    now = datetime.now(timezone.utc)
    expire = now + (
        expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    )
    to_encode.update({"iat": now, "exp": expire})
    return jwt.encode(to_encode, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def _decode(credentials: HTTPAuthorizationCredentials) -> dict:
    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    # M7 修复：强制断言主体声明存在，令牌与用户弱绑定的缺陷
    if not payload.get("sub"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token: missing subject",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return payload


def verify_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> dict:
    """强制认证依赖：无凭证直接 401。"""
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return _decode(credentials)


def _assert_subject_matches_db(payload: dict) -> None:
    """S6：回查数据库，确认主体仍存在、角色未被变更、且令牌不早于最近一次改密。

    只凭 JWT 声明授权时，任何持有合法签名令牌的伪造主体都能取得管理权限
    （例如本地 scripts/issue_token.py 可直接签发 admin 令牌）；更常见的是
    **角色变更不即时生效**——把管理员降级为 user 后，其旧令牌在有效期内
    （默认 30 分钟）仍能通过 `require_role("admin")`，即仍可上传/删除知识库。
    因此本校验默认开启（见 `settings.should_verify_role_against_db`）。

    延迟导入 user_service / storage 以避免与 user_service -> middleware.auth
    形成循环依赖。

    说明：本函数在 `require_role` 内被调用，即只作用于特权端点；`verify_token`
    不承担这次查询，普通接口没有额外开销。
    """
    from app.services.storage import epoch_from_db_time
    from app.services.user_service import user_service

    state = user_service.get_auth_state(str(payload.get("sub") or ""))
    if state is None or state.get("role") != payload.get("role"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token: subject not valid",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 改密后旧令牌立即失效。旧令牌（本次改动前签发）没有 iat，无法比较，
    # 会在最长 30 分钟的有效期后自然淘汰，属有界的一次性过渡。
    changed_at = epoch_from_db_time(state.get("password_changed_at"))
    issued_at = payload.get("iat")
    if changed_at is not None and issued_at is not None:
        if float(issued_at) < changed_at:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token: credentials changed",
                headers={"WWW-Authenticate": "Bearer"},
            )


def require_role(*roles: str) -> Callable:
    """生成角色校验依赖，未授权角色返回 403（集中式授权，默认拒绝）。

    校验通过后回查数据库确认主体与角色仍一致（见 `_assert_subject_matches_db`
    与 `settings.should_verify_role_against_db`，默认开启）——保证角色变更与
    改密即时生效，而不是等旧令牌自然过期。仅对特权端点生效，普通接口不承担
    这次查询开销。
    """
    allowed = set(roles)

    def _dependency(payload: dict = Depends(verify_token)) -> dict:
        if payload.get("role") not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient privileges",
            )
        if settings.should_verify_role_against_db:
            _assert_subject_matches_db(payload)
        return payload

    return _dependency
