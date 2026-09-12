# backend/app/middleware/auth.py
"""JWT 认证与集中式角色授权。

安全要点：
- C2 修复：`verify_token` 无凭证时抛 401，不再返回 None（原实现导致鉴权被静默绕过）。
- 角色校验集中在 `require_role`，各接口不自行判断 role，便于后续扩展为 RBAC 表。
"""
from datetime import datetime, timedelta, timezone
from typing import Callable

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from passlib.context import CryptContext

from app.config.settings import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
security = HTTPBearer(auto_error=False)

VALID_ROLES = ("admin", "user")


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    """签发 JWT。调用方应携带 sub 与 role 声明。"""
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def _decode(credentials: HTTPAuthorizationCredentials) -> dict:
    try:
        return jwt.decode(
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


def require_role(*roles: str) -> Callable:
    """生成角色校验依赖，未授权角色返回 403（集中式授权，默认拒绝）。"""
    allowed = set(roles)

    def _dependency(payload: dict = Depends(verify_token)) -> dict:
        if payload.get("role") not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient privileges",
            )
        return payload

    return _dependency
