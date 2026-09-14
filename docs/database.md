# 数据库设计文档

> 更新时间：2026-09-12 ｜ 双后端：SQLite（零依赖默认）｜ PostgreSQL 16 + pgvector（生产）

## 1. 概述

系统采用**双后端**设计，通过 `DB_BACKEND` 环境变量切换：

| 后端 | 默认 | 向量检索 | JSON 字段 | 适用 |
|------|------|---------|-----------|------|
| SQLite | ✅ | 应用层余弦相似度（`vector_store.py`） | TEXT（`json_extract`） | 本地开发/演示 |
| PostgreSQL | — | pgvector `<=>`（IVFFlat） | JSONB（`->>`） | 生产 |

建表语句在 `app/services/storage.py` 中按方言**显式分两份**（非字符串替换），由 `DatabaseManager.ensure_tables()` 幂等执行。

## 2. 表结构

### 2.1 `documents` — 知识库文档切片

| 字段 | SQLite 类型 | PostgreSQL 类型 | 说明 |
|------|------------|----------------|------|
| id | TEXT (PK) | VARCHAR(64) (PK) | 切片 ID（`chunk_<uuid>_<i>`） |
| content | TEXT | TEXT | 切片文本内容 |
| metadata | TEXT | JSONB | `{doc_key, source, filename, strategy, uploaded_by, ...}` |
| doc_type | TEXT | VARCHAR(16) | text / image / table / mixed |
| embedding | TEXT | vector(512) | 向量（SQLite 存 JSON 文本，PG 存 pgvector） |
| created_at | TIMESTAMP | TIMESTAMP | 创建时间 |

索引：`idx_documents_type`；PG 另有 `idx_documents_embedding`（ivfflat, vector_cosine_ops, lists=100）。

> `metadata.doc_key` 是**一次上传**的文档身份（uuid），用于溯源与替换判定；
> 替换边界为 `(uploaded_by, filename)` —— 不同上传者的同名文档互不覆盖。

### 2.2 `chat_sessions` — 会话

| 字段 | 类型 | 说明 |
|------|------|------|
| id | TEXT (PK) | 会话 ID（前端生成） |
| user_id | TEXT | 所属用户（IDOR 隔离依据） |
| title | TEXT | 标题 |
| messages | TEXT/JSONB | 消息数组（前端展示用；对话记忆由 checkpointer 另管） |
| created_at / updated_at | TIMESTAMP | 时间戳 |

索引：`idx_chat_sessions_user (user_id, updated_at)`。

### 2.3 `users` — 用户

| 字段 | 类型 | 说明 |
|------|------|------|
| id | TEXT (PK) | 用户 ID（uuid hex 16 位） |
| username | TEXT UNIQUE | 用户名（3-64 字符） |
| password_hash | TEXT | bcrypt(rounds=12) 哈希 |
| role | TEXT | admin / user |
| nickname | TEXT | 昵称 |
| avatar_key | TEXT | 头像对象 key（存对象存储，不存 DB） |
| created_at | TIMESTAMP | 注册时间 |

索引：`idx_users_username`（UNIQUE）。

### 2.4 `system_prompts` — 提示词（当前生效版本）

| 字段 | 类型 | 说明 |
|------|------|------|
| key | TEXT (PK) | 提示词 key（intent_classifier / answer_generator / summarizer） |
| content | TEXT | 当前内容 |
| version | INTEGER | 版本号 |
| updated_by | TEXT | 更新人 |
| updated_at | TIMESTAMP | 更新时间 |

### 2.5 `prompt_history` — 提示词版本历史

| 字段 | 类型 | 说明 |
|------|------|------|
| id | INTEGER (PK, 自增) | 主键 |
| key | TEXT | 提示词 key |
| version | INTEGER | 版本号 |
| content | TEXT | 该版本内容 |
| updated_by | TEXT | 更新人 |
| created_at | TIMESTAMP | 创建时间 |

索引：`idx_prompt_history_key (key, version)`。

> 回滚语义：回滚会基于历史版本**生成一个新版本**，而非物理删除，保证审计可追溯。

### 2.6 `user_behavior_logs` — 行为日志

| 字段 | 类型 | 说明 |
|------|------|------|
| id | INTEGER (PK, 自增) | 主键 |
| user_id | TEXT | 用户 ID（匿名可为空） |
| action | TEXT | 动作（register / login / login_failed / delete_session / summarize_conversation / update_prompt ...） |
| detail | TEXT/JSONB | 行为元数据（仅元数据，不含对话原文） |
| ip | TEXT | 客户端 IP |
| created_at | TIMESTAMP | 时间 |

索引：`idx_behavior_user (user_id, created_at)`。

### 2.7 `checkpoints` — LangGraph 对话记忆（自动创建）

由 `langgraph-checkpoint-sqlite` 自动管理，存储每个 `thread_id`（= session_id）的图状态（含累积的 `messages`），实现多轮对话记忆。路径见 `CHECKPOINT_DB_PATH`。

## 3. ER 关系

```
users 1 ──── N chat_sessions        (chat_sessions.user_id → users.id)
users 1 ──── N user_behavior_logs   (user_behavior_logs.user_id → users.id)
system_prompts 1 ──── N prompt_history (prompt_history.key → system_prompts.key)
documents 独立（知识库切片，无外键，metadata 内联来源信息）
```

## 4. 方言适配

代码通过 `app/services/storage.py` 的两个助手统一方言差异：

- `json_field(column, key)` → SQLite `json_extract(col, '$.key')` / PG `col ->> 'key'`
- `json_param(placeholder)` → SQLite 直接写 TEXT / PG `CAST(:p AS jsonb)`

会话保存采用**应用层 UPSERT**（先 UPDATE 后 INSERT），彻底摆脱方言特性依赖。
