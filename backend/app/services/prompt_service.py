# backend/app/services/prompt_service.py
"""系统提示词服务：管理员可覆盖默认提示词，支持版本历史与回滚。

读取策略：DB 优先，缺失则回退 `core/prompts.py` 的默认值 —— 保证首次部署（表为空）
也能正常工作，且「恢复默认」只需删除覆盖记录。

不引入进程内缓存：避免多进程/多实例下的缓存一致性问题，
SQLite 与 PostgreSQL 的单次主键查询开销可忽略。
"""
from sqlalchemy import text

from app.core.prompts import DEFAULT_PROMPTS
from app.services.storage import db, to_iso

# 各提示词允许出现的模板变量。
#
# 保存的提示词会被 `ChatPromptTemplate` 当作 f-string 模板解析，未转义的
# `{` / `}` 会被当成变量名：一旦写入，生成链路每次调用都抛错、**全站问答失效**，
# 而回滚这一步只有管理员能操作（代码审查 P2-8）。因此保存前先按白名单校验。
_PROMPT_VARIABLES: dict[str, set[str]] = {
    "intent_classifier": set(),
    "answer_generator": {"role_prompt"},
    "summarizer": set(),
}


def _validate_template(key: str, content: str) -> None:
    """校验提示词可作为模板安全渲染，不合法则抛 ValueError。"""
    from langchain_core.prompts import ChatPromptTemplate

    try:
        template = ChatPromptTemplate.from_messages([("system", content)])
    except Exception as exc:  # noqa: BLE001
        raise ValueError(
            f"提示词包含无法解析的模板语法（{type(exc).__name__}）："
            "如需字面量花括号，请写成 {{ 与 }}"
        ) from exc

    allowed = _PROMPT_VARIABLES.get(key)
    if allowed is None:
        return  # 未知 key（历史自定义）不受变量白名单约束

    unexpected = set(template.input_variables) - allowed
    if unexpected:
        scope = f"仅允许 {'、'.join(sorted(allowed))}" if allowed else "本提示词不应包含变量"
        raise ValueError(
            f"提示词包含未支持的模板变量：{'、'.join(sorted(unexpected))}（{scope}）；"
            "如需字面量花括号，请写成 {{ 与 }}"
        )


class PromptService:
    def get(self, key: str) -> str:
        """取当前生效内容（覆盖优先，否则默认值）。"""
        session = db.get_session()
        try:
            row = session.execute(
                text("SELECT content FROM system_prompts WHERE key = :k"), {"k": key}
            ).first()
        finally:
            session.close()

        if row is not None:
            return row._mapping["content"]
        return DEFAULT_PROMPTS.get(key, "")

    def get_info(self, key: str) -> dict | None:
        """返回单个提示词的完整信息，与 `get_all()` 的元素同构。

        供 update / rollback / reset 复用：三个动作此前各自返回不同字段集
        （{key,content,version} / {key,content,is_overridden}），同一资源在
        不同动作下结构不一致（代码审查 P2-2c）。

        key 既不在默认集合、也无覆盖记录时返回 None，由调用方转 404。
        """
        session = db.get_session()
        try:
            row = session.execute(
                text("""
                    SELECT key, content, version, updated_by, updated_at
                    FROM system_prompts WHERE key = :k
                """),
                {"k": key},
            ).first()
        finally:
            session.close()

        default = DEFAULT_PROMPTS.get(key)
        if row is None:
            if default is None:
                return None
            return {
                "key": key,
                "content": default,
                "default_content": default,
                "version": 0,
                "updated_by": None,
                "updated_at": None,
                "is_overridden": False,
            }

        m = row._mapping
        return {
            "key": key,
            "content": m["content"],
            "default_content": default,
            "version": m["version"],
            "updated_by": m["updated_by"],
            "updated_at": to_iso(m["updated_at"]),
            "is_overridden": True,
        }

    def get_all(self) -> list[dict]:
        """列出全部提示词（含是否有覆盖、当前版本）。"""
        session = db.get_session()
        try:
            rows = session.execute(
                text("""
                    SELECT key, content, version, updated_by, updated_at
                    FROM system_prompts
                """)
            ).fetchall()
        finally:
            session.close()

        overrides = {r._mapping["key"]: r._mapping for r in rows}

        result: list[dict] = []
        for key, default_content in DEFAULT_PROMPTS.items():
            override = overrides.pop(key, None)
            if override is None:
                result.append(
                    {
                        "key": key,
                        "content": default_content,
                        "default_content": default_content,
                        "version": 0,
                        "updated_by": None,
                        "updated_at": None,
                        "is_overridden": False,
                    }
                )
            else:
                result.append(
                    {
                        "key": key,
                        "content": override["content"],
                        "default_content": default_content,
                        "version": override["version"],
                        "updated_by": override["updated_by"],
                        "updated_at": to_iso(override["updated_at"]),
                        "is_overridden": True,
                    }
                )

        # 历史遗留的自定义 key（不在默认集合中）也一并返回，避免管理端「看不到」
        for key, override in overrides.items():
            result.append(
                {
                    "key": key,
                    "content": override["content"],
                    "default_content": None,
                    "version": override["version"],
                    "updated_by": override["updated_by"],
                    "updated_at": to_iso(override["updated_at"]),
                    "is_overridden": True,
                }
            )
        return result

    def update(self, key: str, content: str, updated_by: str | None) -> dict:
        """保存提示词：写入当前值 + 追加版本快照，version 自增。

        L13：版本号改为在同一事务内由 `MAX(version)+1` 求得，取代原先
        「读 system_prompts.version → 加一 → 写回」的读改写。残余风险：PG 的
        READ COMMITTED 下两次并发提交仍可能取到同一版本号（管理端并发点击概率极低），
        彻底解决需给 (key, version) 加唯一约束并重试。
        """
        if not content or not content.strip():
            raise ValueError("提示词内容不能为空")
        _validate_template(key, content)

        session = db.get_session()
        try:
            row = session.execute(
                text(
                    "SELECT COALESCE(MAX(version), 0) + 1 AS next_version "
                    "FROM prompt_history WHERE key = :k"
                ),
                {"k": key},
            ).first()
            version = int(row._mapping["next_version"])

            existing = session.execute(
                text("SELECT version FROM system_prompts WHERE key = :k"), {"k": key}
            ).first()

            if existing:
                session.execute(
                    text("""
                        UPDATE system_prompts
                        SET content = :c, version = :v, updated_by = :u,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE key = :k
                    """),
                    {"c": content, "v": version, "u": updated_by, "k": key},
                )
            else:
                session.execute(
                    text("""
                        INSERT INTO system_prompts (key, content, version, updated_by, updated_at)
                        VALUES (:k, :c, :v, :u, CURRENT_TIMESTAMP)
                    """),
                    {"k": key, "c": content, "v": version, "u": updated_by},
                )

            session.execute(
                text("""
                    INSERT INTO prompt_history (key, version, content, updated_by, created_at)
                    VALUES (:k, :v, :c, :u, CURRENT_TIMESTAMP)
                """),
                {"k": key, "v": version, "c": content, "u": updated_by},
            )
            session.commit()
        finally:
            session.close()

        # 行刚写入，get_info 必然命中；返回完整结构以便与 list 元素同构
        return self.get_info(key)

    def history(self, key: str, limit: int = 20) -> list[dict]:
        session = db.get_session()
        try:
            rows = session.execute(
                text("""
                    SELECT version, content, updated_by, created_at
                    FROM prompt_history
                    WHERE key = :k
                    ORDER BY version DESC LIMIT :lim
                """),
                {"k": key, "lim": limit},
            ).fetchall()
        finally:
            session.close()

        return [
            {
                "version": r._mapping["version"],
                "content": r._mapping["content"],
                "updated_by": r._mapping["updated_by"],
                "created_at": to_iso(r._mapping["created_at"]),
            }
            for r in rows
        ]

    def rollback(self, key: str, version: int, updated_by: str | None) -> dict:
        """回滚到指定历史版本。回滚本身也产生一个新版本，保留审计链。"""
        session = db.get_session()
        try:
            row = session.execute(
                text("""
                    SELECT content FROM prompt_history
                    WHERE key = :k AND version = :v
                """),
                {"k": key, "v": version},
            ).first()
        finally:
            session.close()

        if row is None:
            raise ValueError(f"版本 {version} 不存在")
        return self.update(key, row._mapping["content"], updated_by)

    def reset(self, key: str) -> dict:
        """恢复默认：删除覆盖记录。

        未知 key（既无默认值也无覆盖记录）抛 ValueError 交由接口转 404——
        原实现对该情况静默返回 content="" 的"成功"响应。
        """
        if self.get_info(key) is None:
            raise ValueError(f"未知的提示词 key: {key}")

        session = db.get_session()
        try:
            session.execute(
                text("DELETE FROM system_prompts WHERE key = :k"), {"k": key}
            )
            session.commit()
        finally:
            session.close()
        return self.get_info(key)


prompt_service = PromptService()
