# backend/app/api/knowledge.py
import os
import json
import uuid
from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Depends
from app.tools.doc_parser import DocParserTool
from app.services.embedding import embedding_service
from app.services.storage import db
from app.middleware.auth import require_role

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])
parser = DocParserTool()


@router.post("/upload")
async def upload_document(
    file: UploadFile = File(...),
    strategy: str = Form("paragraph"),
    chunk_size: int = Form(1024),
    chunk_overlap: int = Form(128),
    _user: dict = Depends(require_role("admin")),
):
    """上传文档并自动解析索引"""
    os.makedirs("uploads", exist_ok=True)
    file_path = f"uploads/{uuid.uuid4()}_{file.filename}"
    with open(file_path, "wb") as f:
        content = await file.read()
        f.write(content)

    # 解析文档
    parse_result = await parser.execute(
        file_path, chunk_strategy=strategy,
        chunk_size=chunk_size, chunk_overlap=chunk_overlap,
    )
    if not parse_result.success:
        raise HTTPException(status_code=400, detail=parse_result.error)

    # 生成向量并入库
    chunks = parse_result.data
    texts = [d.content for d in chunks]
    embeddings = await embedding_service.embed_texts(texts)

    session = db.get_session()
    try:
        from sqlalchemy import text
        for chunk, vec in zip(chunks, embeddings):
            session.execute(
                text("""
                    INSERT INTO documents (id, content, metadata, doc_type, embedding)
                    VALUES (:id, :content, CAST(:metadata AS jsonb), :doc_type, CAST(:embedding AS vector))
                    ON CONFLICT (id) DO NOTHING
                """),
                {
                    "id": chunk.id,
                    "content": chunk.content,
                    "metadata": json.dumps({
                        **chunk.metadata,
                        "filename": file.filename,
                        "strategy": strategy,
                    }, ensure_ascii=False),
                    "doc_type": chunk.doc_type,
                    "embedding": str(vec),
                },
            )
        session.commit()
    finally:
        session.close()

    return {
        "status": "success",
        "chunks": len(chunks),
        "filename": file.filename,
        "strategy": strategy,
    }


@router.get("/list")
async def list_documents():
    """列出知识库文档"""
    session = db.get_session()
    try:
        from sqlalchemy import text
        rows = session.execute(
            text("""
                SELECT DISTINCT metadata->>'filename' as filename,
                       COUNT(*) as chunks,
                       MAX(created_at) as updated_at
                FROM documents
                GROUP BY metadata->>'filename'
                ORDER BY updated_at DESC
            """)
        ).fetchall()
        return {
            "documents": [
                {"filename": r[0], "chunks": r[1], "updated_at": str(r[2])}
                for r in rows
            ]
        }
    finally:
        session.close()


@router.delete("/delete")
async def delete_document(filename: str, _user: dict = Depends(require_role("admin"))):
    """删除文档、向量及已上传的文件"""
    session = db.get_session()
    try:
        from sqlalchemy import text
        # 先查出关联的文件路径，用于清理上传目录
        rows = session.execute(
            text("SELECT DISTINCT metadata->>'source' as source FROM documents WHERE metadata->>'filename' = :filename"),
            {"filename": filename},
        ).fetchall()

        # 删除数据库记录
        session.execute(
            text("DELETE FROM documents WHERE metadata->>'filename' = :filename"),
            {"filename": filename},
        )
        session.commit()

        # 同步删除物理文件
        for row in rows:
            file_path = row[0]
            if file_path and os.path.exists(file_path):
                os.remove(file_path)

        return {"status": "deleted", "filename": filename, "files_cleaned": len(rows)}
    finally:
        session.close()
