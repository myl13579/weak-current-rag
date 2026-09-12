# 代码仓库系统检查报告

> 检查时间：2026-09-12 ｜ 范围：weak-current-rag（后端 + 前端 + 脚本 + 文档）

---

## 一、冗余 / 未使用 / 废弃文件

### 1.1 建议删除（整文件冗余）

| 文件 | 作用 | 现状 | 建议 |
|------|------|------|------|
| `backend/app/core/response_builder.py` | 旧响应生成器（httpx 直调 LLM） | `ResponseBuilder` 类**未被任何代码调用**（已被 `nodes.py` 的 `generate_node` 取代）；仅 `ROLE_PROMPTS` 字典仍被 `nodes.py` 引用 | 迁移 `ROLE_PROMPTS` 到 `prompts.py` 后删除本文件 |
| `backend/app/tools/hybrid_search.py` | 旧混合检索工具（手写 RRF） | 仅被 `RetrieverAgent.retrieve()` 引用，而该方法本身是死代码（检索已改用 `retrievers/hybrid_retriever.py` 的 LangChain `EnsembleRetriever`） | 删除 |
| `frontend/src/hooks/useChat.ts` | 旧 SSE 聊天 Hook | 未被任何组件 import（`ChatPage` 已改用 `useChatStream`） | 删除 |

### 1.2 部分冗余（死代码，建议精简）

| 文件 | 问题 | 建议 |
|------|------|------|
| `backend/app/core/retriever_agent.py` | `retrieve()` 方法 + `__init__` 里的 vector/keyword/hybrid/reranker 工具是死代码；仅 `web_fallback()`（用 web 工具）被 `nodes.py` 使用 | 精简为只保留 `web_fallback()` + WebSearchTool |
| `backend/app/services/llm_service.py` | 仅被 `intent_classifier.py`（Function Calling 兜底）使用；`response_builder.py` 的引用是死代码 | 若意图分类兜底也改用 `llm_factory.get_chat_model()`，则可整体删除 |
| `backend/app/core/intent_classifier.py` | `INTENT_CLASSIFIER_PROMPT` 与 `prompts.py` 的 `INTENT_SYSTEM_PROMPT` 重复定义 | 兜底保留，但提示词应复用 `prompts.py`，消除双份 |

### 1.3 已清理 ✅

| 文件 | 处理 |
|------|------|
| `backend/scripts/_probe_llm.py` | 已删除（临时诊断脚本） |
| `backend/scripts/_verify_f20.py` | 已删除（临时验证脚本） |

---

## 二、未解决问题清单

### 2.1 未完成功能（README 路线图，按优先级）

| 优先级 | 项 | 说明 |
|--------|----|------|
| 高 | 中文分词 | 关键词检索 `to_tsvector('simple')` / SQLite LIKE 均未分词，中文长句召回低（计划 `pg_jieba`/jieba） |
| 高 | 向量索引 HNSW | 当前 PG 用 IVFFlat，大规模下精度/速度待升级 |
| 中 | 查询改写（HyDE/Multi-Query） | 模糊查询召回率待提升 |
| 中 | 本地重排序 | bge-reranker-v2-m3 作为 Cohere 免费 fallback |
| 中 | 语义分块 | 基于 embedding 相似度的智能切分 |
| 中 | 用户反馈 | 点赞/点踩 + 隐式反馈采集 |
| 中 | HttpOnly Cookie | token 从 localStorage 升级（需配套改造 WS 首帧认证） |
| 低 | 缓存层 | Embedding 缓存 + 语义缓存（GPTCache） |
| 低 | Prompt 优化 | Few-shot + CoT |

### 2.2 潜在缺陷 / 技术债

| # | 缺陷 | 位置 | 严重度 |
|---|------|------|--------|
| 1 | `Document.images` 字段未使用 | `models/schemas.py` | 🟡 低 |
| 2 | `import os` 写在函数内 | `api/user.py` `upload_avatar` | 🟡 低 |
| 3 | Claude 流式未实现（`NotImplementedError`） | `services/llm_service.py` | 🟠 中（仅 Claude 备选） |
| 4 | 新旧 LLM 双轨并行 | `llm_service.py`（httpx）vs `llm_factory.py`（LangChain） | 🟠 中 |
| 5 | `web_search._direct_search` 用正则解析 Bing HTML | `tools/web_search.py` | 🟠 中（脆弱，需 API fallback） |
| 6 | 端到端问答链路未实测 | 全链路 | 🟠 中（需 LLM Key） |
| 7 | 15 个提交未 push 远端 | Git | 🟠 中 |

### 2.3 已达标 ✅

- ✅ 对话记忆（checkpointer）、RAGAS 评估、LangSmith 可观测性 —— M6 已完成
- ✅ 权限体系、管理员控制台、安全加固（C1-C4 / H1-H5 / M1-M7）—— 已完成

---

## 三、可维护性 & 可读性评估

### 3.1 优点（已达标 ✅）

- **分层清晰**：`api / core / services / tools / retrievers / middleware / config` 职责明确
- **类型完善**：后端 TypedDict + Pydantic，前端 TypeScript 全类型
- **注释规范**：关键逻辑中文注释 + 安全要点标注
- **验证齐全**：6 个 verify/e2e 脚本 + 前端 tsc，全量回归通过
- **安全到位**：SQL 参数绑定、XSS 消毒、路径遍历防护、限流、JWT 声明校验

### 3.2 待改进问题

| 问题 | 说明 | 建议 |
|------|------|------|
| 🔴 双轨并行（最大） | LangChain 新实现（`llm_factory`/`graph`/`nodes`/`retrievers`）与旧实现（`llm_service`/`response_builder`/`retriever_agent`/`intent_classifier`/`tools`）并存，旧实现大多已死但未清理 | 按第一部分清单清理，收敛到 LangChain 单轨 |
| 🟠 重复逻辑 | `response_builder.py` 的 context 格式化与 `nodes.py` `_format_context` 重复；`intent_classifier.py` prompt 与 `prompts.py` 重复 | 收敛到 `nodes.py`/`prompts.py` |
| 🟠 命名混淆 | `retrievers/hybrid_retriever.py`（新）vs `tools/hybrid_search.py`（旧）；`retriever_agent.py` 名不副实（已非 Agent） | 删旧留新，重命名 |
| 🟡 单函数偏长 | `nodes.py` `generate_node`、`web_search.py` `_direct_search` | 可拆子函数 |
| 🟡 魔法数字 | `drop_threshold=0.35`、RRF `k=60`、bcrypt `rounds=12` 部分已配置化，部分仍硬编码 | 统一入 settings |

---

## 四、仓库整理（本轮已执行）

### 4.1 已清理 ✅

- 删除临时诊断脚本 `_probe_llm.py`、`_verify_f20.py`
- 确认：项目业务代码（`backend/app`、`frontend/src`）**无** `print`/`console.log`/`debugger`/TODO/FIXME 残留

### 4.2 已完善文档 ✅

| 文档 | 状态 |
|------|------|
| `docs/api.md`（接口文档） | ✅ 新增 |
| `docs/database.md`（数据库设计） | ✅ 新增 |
| `docs/deployment.md`（部署手册） | ✅ 新增 |
| `docs/operations.md`（运维手册） | ✅ 新增 |
| `README.md` | ✅ 更新（架构/特性/技术栈/API/路线图 + 文档索引） |

### 4.3 目录结构评估

当前目录结构**已规范**（分层清晰、脚本集中在 `scripts/`、文档在 `docs/`），无需大调整；唯一建议是清理第一部分的冗余文件后更简洁。

---

## 五、结论

- **整体健康**：项目架构清晰、安全到位、验证齐全，已达到「完整可演示」状态。
- **最大技术债**：新旧实现双轨并行导致的死代码，建议按第一部分清单清理。
- **最紧急动作**：15 个提交未 push 远端，建议尽快推送。
