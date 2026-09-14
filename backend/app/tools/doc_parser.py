# backend/app/tools/doc_parser.py
import logging
import os
import uuid
from app.tools.base import BaseTool
from app.models.schemas import Document, ToolResult

logger = logging.getLogger(__name__)


class DocParserTool(BaseTool):
    name = "doc_parser"
    description = "文档解析：PDF/Word/TXT 提取文字，支持三种分块策略"

    async def execute(self, file_path: str, chunk_strategy: str = "paragraph",
                      chunk_size: int = 1024, chunk_overlap: int = 128) -> ToolResult:
        try:
            ext = os.path.splitext(file_path)[1].lower()
            raw_text = self._extract_text(file_path, ext)
            if not raw_text.strip():
                return ToolResult(success=False, data=[], error="未从文件中提取到文字")
            chunks = self._chunk_text(raw_text, chunk_strategy, chunk_size, chunk_overlap)
            doc_id_prefix = uuid.uuid4().hex[:12]
            docs = [
                Document(
                    id=f"chunk_{doc_id_prefix}_{i}",
                    content=chunk,
                    metadata={"source": file_path, "chunk_index": i, "strategy": chunk_strategy},
                    doc_type="text",
                )
                for i, chunk in enumerate(chunks) if chunk.strip()
            ]
            return ToolResult(success=True, data=docs)
        except Exception:  # noqa: BLE001
            # M2：内部细节（文件路径/解析堆栈）仅入日志，对外返回通用错误
            logger.exception("文档解析失败 file=%r", file_path)
            return ToolResult(success=False, data=[], error="文档解析失败，请检查文件格式")

    def _extract_text(self, file_path: str, ext: str) -> str:
        if ext == ".pdf":
            import fitz
            doc = fitz.open(file_path)
            return "\n\n".join(page.get_text() for page in doc)
        elif ext == ".docx":
            # 不含 .doc：python-docx 读不了 Word 97-2003 的二进制格式，
            # 该扩展名已从上传白名单移除（代码审查 P1-2）
            from docx import Document as DocxDocument
            docx = DocxDocument(file_path)
            return "\n\n".join(p.text for p in docx.paragraphs if p.text.strip())
        else:
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                return f.read()

    def _chunk_text(self, text: str, strategy: str,
                    chunk_size: int, chunk_overlap: int) -> list[str]:
        if strategy == "chapter":
            return self._chunk_by_chapter(text)
        elif strategy == "paragraph":
            return self._chunk_by_paragraph(text)
        else:
            return self._chunk_by_token(text, chunk_size, chunk_overlap)

    def _chunk_by_chapter(self, text: str) -> list[str]:
        import re
        chapters = re.split(r'(?=^第[一二三四五六七八九十百千]+[章节篇])', text, flags=re.MULTILINE)
        return [c.strip() for c in chapters if c.strip()]

    def _chunk_by_paragraph(self, text: str) -> list[str]:
        paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
        merged = []
        for p in paragraphs:
            if merged and len(merged[-1]) < 50:
                merged[-1] += "\n" + p
            else:
                merged.append(p)
        return [p for p in merged if len(p) > 20] or [text]

    def _chunk_by_token(self, text: str, chunk_size: int, overlap: int) -> list[str]:
        import re
        sentences = re.split(r'(?<=[。！？；\n])', text)
        chunks, current, current_len = [], [], 0
        for sent in sentences:
            sent_len = len(sent)
            if current_len + sent_len > chunk_size and current:
                chunks.append("".join(current))
                # 计算 overlap 的字符数
                overlap_chars = ""
                overlap_count = 0
                for s in reversed(current):
                    if overlap_count + len(s) >= overlap:
                        break
                    overlap_chars = s + overlap_chars
                    overlap_count += len(s)
                current = [overlap_chars] if overlap_chars else []
                current_len = len(overlap_chars)
            current.append(sent)
            current_len += sent_len
        if current:
            chunks.append("".join(current))
        return chunks
