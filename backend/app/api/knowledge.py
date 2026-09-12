# backend/app/api/knowledge.py
import os
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import text

from app.middleware.auth import require_role
from app.services.embedding import embedding_service
from app.services.storage import db, json_field
from app.services.vector_store import vector_store
from app.tools.doc_parser import DocParserTool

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
    """上传文档并自动解析索引（需 admin 权限）。"""
    os.makedirs("uploads", exist_ok=True)
    file_path = f"uploads/{uuid.uuid4()}_{file.filename}"
    with open(file_path, "wb") as fh:
        fh.write(await file.read())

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

    tuples = [
        (
            chunk.id,
            chunk.content,
            {**chunk.metadata, "filename": file.filename, "strategy": strategy},
            chunk.doc_type,
        )
        for chunk in chunks
    ]
    vector_store.upsert_chunks(tuples, embeddings)

    return {
        "status": "success",
        "chunks": len(chunks),
        "filename": file.filename,
        "strategy": strategy,
    }


@router.get("/list")
async def list_documents():
    """列出知识库文档（按文件名聚合）。"""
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
                "updated_at": str(row._mapping["updated_at"]),
            }
            for row in rows
        ]
    }


@router.delete("/delete")
async def delete_document(
    filename: str, _user: dict = Depends(require_role("admin"))
):
    """删除文档、向量及已上传的物理文件（需 admin 权限）。"""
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

    files_cleaned = 0
    for row in rows:
        path = row._mapping["source"]
        if path and os.path.exists(path):
            os.remove(path)
            files_cleaned += 1

    return {"status": "deleted", "filename": filename, "files_cleaned": files_cleaned}
