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
    """签发 JWT。调用方必须携带非空 sub 声明（M7 修复：强制主体绑定）。"""
    subject = str(data.get("sub") or "").strip()
    if not subject:
        raise ValueError("JWT 签发必须包含非空 sub 声明")
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    )
    to_encode.update({"exp": expire})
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
    """S6：回查数据库，确认主体仍存在且角色未被降级。

    只凭 JWT 声明授权时，任何持有合法签名令牌的伪造主体都能取得管理权限
    （例如本地 scripts/issue_token.py 可直接签发 admin 令牌）。延迟导入
    user_service 以避免与 user_service -> middleware.auth 形成循环依赖。
    """
    from app.services.user_service import user_service

    user = user_service.get_by_id(str(payload.get("sub") or ""))
    if user is None or user.get("role") != payload.get("role"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token: subject not valid",
            headers={"WWW-Authenticate": "Bearer"},
        )


def require_role(*roles: str) -> Callable:
    """生成角色校验依赖，未授权角色返回 403（集中式授权，默认拒绝）。

    生产环境额外回查数据库校验主体与角色（见 should_verify_role_against_db）；
    仅对特权端点生效，普通接口不承担额外查询开销。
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
