# backend/app/api/user.py
"""个人资料接口：读取 / 修改（昵称、密码） / 头像上传与读取。

头像安全（对应审计 8.2）：类型白名单 + 大小上限 + 魔术字节校验，
存储走对象存储，数据库只保存对象 key。
"""
import uuid

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel, Field

from app.api.auth import client_ip
from app.middleware.auth import verify_token
from app.models.responses import AvatarUploadResponse, UserPublic
from app.services.behavior_service import behavior_service
from app.services.storage import storage
from app.services.user_service import user_service

router = APIRouter(prefix="/api/user", tags=["user"])

# 扩展名 -> 媒体类型（上传时已按魔术字节限定为这三种）
_AVATAR_MEDIA_TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}

MAX_AVATAR_BYTES = 2 * 1024 * 1024
MAGIC_BYTES = {
    b"\xff\xd8\xff": "jpg",
    b"\x89PNG\r\n\x1a\n": "png",
    b"RIFF": "webp",  # WEBP 以 RIFF....WEBP 开头，此处仅做前缀校验
}


class ProfileUpdate(BaseModel):
    nickname: str | None = Field(default=None, min_length=1, max_length=64)
    password: str | None = Field(default=None, min_length=8, max_length=64)


def _detect_image_type(head: bytes) -> str | None:
    for magic, name in MAGIC_BYTES.items():
        if head.startswith(magic):
            return name
    return None


@router.get("/profile", response_model=UserPublic)
async def get_profile(payload: dict = Depends(verify_token)):
    user = user_service.get_by_id(str(payload.get("sub", "")))
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    return user


@router.put("/profile", response_model=UserPublic)
async def update_profile(
    req: ProfileUpdate, request: Request, payload: dict = Depends(verify_token)
):
    try:
        user = user_service.update_profile(
            str(payload["sub"]), nickname=req.nickname, password=req.password
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    behavior_service.log(
        str(payload["sub"]),
        "update_profile",
        {"nickname": bool(req.nickname), "password": bool(req.password)},
        client_ip(request),
    )
    return user


@router.post("/avatar", response_model=AvatarUploadResponse)
async def upload_avatar(
    request: Request,
    file: UploadFile = File(...),
    payload: dict = Depends(verify_token),
):
    content = await file.read()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="文件为空")
    if len(content) > MAX_AVATAR_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="头像不得超过 2MB"
        )

    ext = _detect_image_type(content[:16])
    if ext is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="仅支持 jpg/png/webp 图片"
        )

    user_id = str(payload["sub"])
    key = f"avatars/{user_id}/{uuid.uuid4().hex}.{ext}"
    tmp_path = f"uploads/{uuid.uuid4().hex}_avatar.{ext}"
    import os

    os.makedirs("uploads", exist_ok=True)
    with open(tmp_path, "wb") as fh:
        fh.write(content)

    try:
        storage.upload_file(key, tmp_path)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

    # 每次上传都生成新 key，不清理旧对象会让头像桶只增不减
    previous = (user_service.get_by_id(user_id) or {}).get("avatar_key")
    user_service.update_profile(user_id, avatar_key=key)
    if previous and previous != key:
        storage.delete_file(str(previous))

    behavior_service.log(user_id, "update_avatar", {"key": key}, client_ip(request))
    return {"avatar_key": key}


@router.get(
    "/avatar",
    response_class=Response,
    # 出参是图片二进制，无法用 Pydantic 模型描述；在此显式声明介质类型，
    # 否则 /docs 上该端点会显示为「无响应内容」
    responses={
        200: {
            "description": "头像图片二进制",
            "content": {
                "image/jpeg": {},
                "image/png": {},
                "image/webp": {},
            },
        }
    },
)
async def get_avatar(payload: dict = Depends(verify_token)):
    """读取当前用户头像（需登录），返回图片二进制。

    前端不能把本接口直接写进 `<img src>`：浏览器不会自动带上 Bearer 令牌，
    而把 token 放进 URL 又会落进访问日志（与 ws-protocol.md 的取舍一致）。
    故前端带鉴权拉取 Blob 后用 objectURL 渲染，见
    `frontend/src/hooks/useAvatarUrl.ts`。

    未设置头像或对象缺失均返回 404，前端据此回退到默认头像。
    """
    user = user_service.get_by_id(str(payload.get("sub", "")))
    key = (user or {}).get("avatar_key")
    if not key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="未设置头像")

    try:
        content = storage.get_bytes(str(key))
    except FileNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="头像文件不存在")

    ext = str(key).rsplit(".", 1)[-1].lower()
    return Response(
        content=content,
        media_type=_AVATAR_MEDIA_TYPES.get(ext, "application/octet-stream"),
        # 头像内容随 key 变化，可安全私有缓存
        headers={"Cache-Control": "private, max-age=300"},
    )
