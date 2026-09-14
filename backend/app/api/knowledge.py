# backend/app/api/knowledge.py
import os
import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import text

from app.middleware.auth import require_role, verify_token
from app.models.responses import (
    KnowledgeDeleteResponse,
    KnowledgeListResponse,
    KnowledgeUploadResponse,
)
from app.services.embedding import embedding_service
from app.services.storage import db, json_field, to_iso
from app.services.vector_store import vector_store
from app.tools.doc_parser import DocParserTool

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])
parser = DocParserTool()

# H2 修复：允许上传的扩展名白名单（与 doc_parser 支持的格式对齐）。
# 不含 .doc：python-docx 无法读取 Word 97-2003 的二进制 .doc（OLE 复合文档），
# 列入白名单会让用户拿到「解析失败」却不知原因（代码审查 P1-2）。
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
_UPLOAD_DIR = Path("uploads")
# M4 修复：单文件大小上限，防止超大文件拖垮解析/向量化（DoS）
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
# 读取分片大小：按块累计长度并在超限时立即中断，避免把超大文件整个读进内存
_READ_CHUNK_BYTES = 1024 * 1024

# 分块策略合法值（原先为裸字符串，非法值会被静默当作 token 策略并原样回显）
ChunkStrategy = Literal["chapter", "paragraph", "fixed_token"]


def _sanitize_filename(filename: str | None) -> tuple[str, str]:
    """校验并清洗上传文件名。

    返回 (安全存储名, 原始展示名)。安全存储名仅由 uuid + 白名单扩展名构成，
    彻底杜绝 `../`、绝对路径、非法扩展名带来的路径遍历风险。
    """
    original = (filename or "").strip()
    if not original:
        raise HTTPException(status_code=400, detail="文件名不能为空")

    ext = Path(original).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件类型 {ext or '(无扩展名)'}，允许："
            + ", ".join(sorted(ALLOWED_EXTENSIONS)),
        )

    # 仅取纯文件名（丢弃任何路径片段），原始名仅作展示与 metadata 用途
    display = os.path.basename(original)
    return f"{uuid.uuid4().hex}{ext}", display


def _cleanup_upload_files(paths: list[str]) -> int:
    """删除 uploads 目录内的物理文件，返回删除数量。

    H2 纵深防御：只允许删除 uploads 目录内的文件，拒绝越界路径；
    越界路径记录后跳过，不做盲目删除。
    """
    cleaned = 0
    uploads_root = _UPLOAD_DIR.resolve()
    for path in paths:
        if not path:
            continue
        try:
            resolved = Path(path).resolve()
        except (OSError, ValueError):
            continue
        if resolved != uploads_root and uploads_root not in resolved.parents:
            continue
        if resolved.exists() and resolved.is_file():
            resolved.unlink()
            cleaned += 1
    return cleaned


@router.post("/upload", response_model=KnowledgeUploadResponse)
async def upload_document(
    file: UploadFile = File(...),
    strategy: ChunkStrategy = Form("paragraph"),
    # 单位是「字符」而非 token（见代码审查 P1-3）；范围校验防止 0/负数导致
    # 切块异常或死循环
    chunk_size: int = Form(1024, ge=64, le=4096),
    chunk_overlap: int = Form(128, ge=0, le=1024),
    _user: dict = Depends(require_role("admin")),
):
    """上传文档并自动解析索引（需 admin 权限）。"""
    if chunk_overlap >= chunk_size:
        raise HTTPException(status_code=400, detail="块间重叠必须小于块大小")

    safe_name, display_name = _sanitize_filename(file.filename)

    # 分片读取并在超限时立即中断：原实现先整包读入再判上限，超大文件仍需
    # 完整落内存（代码审查 P2-4）
    content = bytearray()
    while True:
        piece = await file.read(_READ_CHUNK_BYTES)
        if not piece:
            break
        content.extend(piece)
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=400,
                detail=f"文件大小超过 {MAX_UPLOAD_BYTES // (1024 * 1024)}MB 上限",
            )

    os.makedirs(_UPLOAD_DIR, exist_ok=True)
    file_path = str(_UPLOAD_DIR / safe_name)
    with open(file_path, "wb") as fh:
        fh.write(content)

    parse_result = await parser.execute(
        file_path,
        chunk_strategy=strategy,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    if not parse_result.success:
        raise HTTPException(status_code=400, detail=parse_result.error)

    chunks = parse_result.data
    embeddings = await embedding_service.embed_texts([chunk.content for chunk in chunks])

    # M4 修复：记录上传者（管理员审核闸门 + 溯源），来源标记便于投毒追溯
    uploaded_by = str(_user.get("sub") or "")
    # 本次上传的文档身份：替换与溯源都以它为准，而不是随机分块 id
    doc_key = uuid.uuid4().hex
    tuples = [
        (
            chunk.id,
            chunk.content,
            {
                **chunk.metadata,
                "doc_key": doc_key,
                "filename": display_name,
                "strategy": strategy,
                "uploaded_by": uploaded_by,
            },
            chunk.doc_type,
        )
        for chunk in chunks
    ]
    # L10：分块 id 随机生成导致重复上传成倍堆积，先清旧再写新；
    # P2-5：替换范围限定为「同一上传者 + 同名」，避免顶掉他人的同名文档
    replaced, stale_sources = vector_store.replace_document(display_name, uploaded_by)
    vector_store.upsert_chunks(tuples, embeddings)
    # 旧版本的物理文件随之清理，否则 uploads 目录只增不减
    files_cleaned = _cleanup_upload_files(stale_sources)

    return {
        "status": "success",
        "chunks": len(chunks),
        "replaced_chunks": replaced,
        "filename": display_name,
        "strategy": strategy,
        "files_cleaned": files_cleaned,
    }


@router.get("/list", response_model=KnowledgeListResponse)
async def list_documents(_user: dict = Depends(verify_token)):
    """列出知识库文档（按文件名聚合，需登录）。"""
    filename_expr = json_field("metadata", "filename")
    session = db.get_session()
    try:
        rows = session.execute(
            text(f"""
                SELECT {filename_expr} AS filename,
                       COUNT(*) AS chunks,
                       MAX(created_at) AS updated_at
                FROM documents
                GROUP BY {filename_expr}
                ORDER BY updated_at DESC
            """)
        ).fetchall()
    finally:
        session.close()

    return {
        "documents": [
            {
                "filename": row._mapping["filename"],
                "chunks": row._mapping["chunks"],
                "updated_at": to_iso(row._mapping["updated_at"]),
            }
            for row in rows
        ]
    }


@router.delete("/delete", response_model=KnowledgeDeleteResponse)
async def delete_document(
    filename: str, _user: dict = Depends(require_role("admin"))
):
    """删除文档、向量及已上传的物理文件（需 admin 权限）。

    管理员视角按文件名删除（知识库列表也按文件名聚合），与上传时的
    「同上传者替换」语义不同：这里是显式的管理动作，不区分上传者。
    """
    filename_expr = json_field("metadata", "filename")
    source_expr = json_field("metadata", "source")

    session = db.get_session()
    try:
        rows = session.execute(
            text(
                f"SELECT DISTINCT {source_expr} AS source FROM documents "
                f"WHERE {filename_expr} = :filename"
            ),
            {"filename": filename},
        ).fetchall()

        session.execute(
            text(f"DELETE FROM documents WHERE {filename_expr} = :filename"),
            {"filename": filename},
        )
        session.commit()
    finally:
        session.close()

    files_cleaned = _cleanup_upload_files(
        [r._mapping["source"] for r in rows if r._mapping["source"]]
    )
    return {"status": "deleted", "filename": filename, "files_cleaned": files_cleaned}
