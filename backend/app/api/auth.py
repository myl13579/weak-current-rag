# backend/app/api/auth.py
"""认证接口：注册 / 登录。

- 注册接口**不接受 role 参数**，防止自助提权；管理员由 scripts/create_admin.py 引导创建。
- 登录失败统一返回「用户名或密码错误」，不区分具体原因，避免账号枚举。
"""
from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.middleware.auth import create_access_token
from app.models.responses import TokenResponse
from app.services.behavior_service import behavior_service
from app.services.user_service import user_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=64)
    nickname: str | None = Field(default=None, max_length=64)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=64)


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.post("/register", response_model=TokenResponse)
async def register(req: RegisterRequest, request: Request):
    try:
        user = user_service.create_user(
            req.username, req.password, role="user", nickname=req.nickname
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    behavior_service.log(user["id"], "register", ip=client_ip(request))
    token = create_access_token({"sub": user["id"], "role": user["role"]})
    return {"token": token, "user": user}


@router.post("/login", response_model=TokenResponse)
async def login(req: LoginRequest, request: Request):
    user = user_service.authenticate(req.username, req.password)
    if user is None:
        behavior_service.log(
            None, "login_failed", {"username": req.username}, client_ip(request)
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误"
        )

    behavior_service.log(user["id"], "login", ip=client_ip(request))
    token = create_access_token({"sub": user["id"], "role": user["role"]})
    return {"token": token, "user": user}
