# weak-current-rag 迁移 LangChain/LangGraph 开发计划

> 版本：v1.5　|　日期：2026-09-12　|　状态：实施中
> 迁移策略：**渐进式**（保留数据库 / Embedding / 前端框架，替换编排层、接入层，并新增权限与实时通信）
> v1.1 变更：新增 WebSocket 通信、前后端解耦、管理员/普通用户权限体系
> v1.2 变更：落地 M1 + M3（LangChain 接入层 / LangGraph 编排层），commit `b85068b`
> v1.3 变更：落地 M2（LangChain 检索层）；**S1 决策确定：全量 WebSocket + wss 加密**
> v1.4 变更：修复安全 Critical C1–C4
> v1.5 变更：落地 M4（WebSocket 全量 + wss）
> v1.6 变更：落地 M5-a（认证底座 + 普通用户主线）
> v1.7 变更：端到端预检 —— 修复 3 处阻塞性缺陷
> v1.8 变更：取消 Docker，改为**本地零依赖部署**（SQLite + 本地文件存储），并**首次完成端到端验证**
> v1.9 变更：落地 M5-b（管理员侧）—— 提示词版本化 + 热更新 + 回滚 + 管理员控制台
> v2.0 变更：修复安全 High H1–H5（XSS 消毒 / 路径遍历 / 提示词注入 / 限流 / tsquery 转义）
> v2.1 变更：落地 M6 增强收尾（checkpointer 对话记忆 / LangSmith / RAGAS / README）
>
> **实施进度**
> - ✅ M1 接入层：`services/llm_factory.py`（ChatOpenAI/ChatAnthropic 统一接入）+ 意图分类 `with_structured_output`
> - ✅ M2 检索层：新增 `retrievers/`（ToolRetriever / RerankCompressor / build_hybrid_retriever），用官方 `EnsembleRetriever` 替换手写 RRF
> - ✅ M3 编排层：`core/state.py` + `core/nodes.py` + `core/graph.py`（StateGraph 六节点 + 两条条件边）
> - ✅ 兼容门面：`orchestrator.py` 委托 graph，对外 API 契约不变
> - ✅ **安全 Critical（C1–C4）**：生产态弱密钥/弱凭证拒绝启动；`verify_token` 无凭证 401；上传/删除接口 `require_role("admin")`；配套 `scripts/issue_token.py`（无 HTTP 后门）
> - ✅ **M4 WebSocket**：`api/ws.py`（首帧认证 / 心跳 / 任务级取消 / ConnectionManager）+ 前端 `ws/client.ts`（指数退避重连）+ CSP 放行 `ws: wss:`；协议见 `docs/ws-protocol.md`
> - ✅ **M5-a 认证与用户主线**：`users`/`system_prompts`/`user_behavior_logs` 建表 + `chat_sessions.user_id`；`api/auth.py`（注册/登录）、`api/user.py`（资料/头像）、`api/sessions.py`（会话 CRUD，按 user_id 隔离）；`scripts/create_admin.py` 引导管理员；前端 `LoginPage` + 路由门卫 + 会话自动保存
> - ✅ 冒烟验证：`verify_migration.py` 17/17、`verify_security.py` 9/9、`verify_ws.py` 7/7、`verify_m5.py` 15/15；前端 `tsc --noEmit` 通过
> - ✅ **安全 High（H1–H5）**：XSS 消毒（dompurify）、路径遍历（basename + 扩展名白名单 + 纯 uuid 存储名）、提示词注入（数据边界声明 + XML 隔离）、限流（内存滑动窗口）、tsquery 转义
> - ✅ **安全 Medium（M1–M7）**：CSP 兼容 WS（M1）、错误信息脱敏（M2）、token 短时效缓解（M3）、知识库投毒上传者溯源 + 大小上限（M4）、密钥日志脱敏（M5）、安全头补齐（M6）、JWT 声明校验（M7）
> - ✅ **M6 增强收尾**：checkpointer 对话记忆（AsyncSqliteSaver + add_messages）、LangSmith 可观测性、RAGAS 评估、README 重写
>
> **端到端预检（v1.7）**：新增 `scripts/check_env.py`（依赖 + 服务连通性 + Embedding 自检）与 `scripts/e2e_smoke.py`（端到端用例）。预检暴露并修复了 **3 处阻塞性缺陷**：
> 1. **`psycopg2` 未安装** → SQLAlchemy 无法解析 `postgresql://` 方言，任何触达数据库的请求都会崩（`ModuleNotFoundError`）。
> 2. **`fastembed` 未安装** → 本地 Embedding 完全不可用。
> 3. **Windows 下 Embedding 模型加载失败** → `huggingface_hub` 创建符号链接因权限失败且未回退为复制，`snapshots` 目录为空，onnxruntime 报 `NoSuchFile`；下载进度却显示 100%、`blobs` 中已有完整 90MB 模型，极具误导性。修复：`embedding.py` 增加 `HF_HUB_DISABLE_SYMLINKS=1`。
>
> 当前 `check_env.py` 结果：依赖与 Embedding **全部 PASS**，仅 PostgreSQL / MinIO 未启动。**端到端仍需先启动这两个服务**（`docker-compose up -d`，需 Docker Desktop 运行）。
>
> **零依赖部署（v1.8）**：Docker 方案取消（`dl.min.io` 不可达、pgvector 在 Windows 无预编译包）。改为**双后端架构**：
> - 数据库：`DB_BACKEND=sqlite`（默认，零依赖）｜`postgres`（生产，pgvector）
> - 对象存储：`STORAGE_BACKEND=local`（默认，本地文件）｜`minio`（生产）
> - 向量检索：SQLite 走应用层余弦相似度（`services/vector_store.py`），PostgreSQL 走 pgvector `<=>`
> - 新增 `start.ps1`（本地一键启动）保留 `start-docker.ps1`（容器模式）
>
> **首次端到端验证通过（25/25）**：`scripts/e2e_smoke.py` exit=0，覆盖建表 / 注册 / 登录 / 权限 403 / 资料读写 / 会话 CRUD / 幂等 / IDOR 隔离 / 行为日志，以及 **RAG 核心链路**（文档上传→切片→向量化→入库→向量检索命中→关键词检索命中→删除）。此前累积的「DB 逻辑未经真实执行」的验证债已清零。
>
> 全量回归：`check_env`、`e2e_smoke`、`verify_migration`(17)、`verify_security`(9)、`verify_ws`(7)、`verify_m5`(15) **全部 exit=0**；前端 `tsc --noEmit` 通过。
>
> 顺带清理：`pyproject.toml` 移除实测未使用的 `unstructured[pdf]` 与 `duckduckgo_search`（二者会引入约 60 个无关传递依赖，显著拖慢部署）。
>
> **⚠️ 依赖变更（重要）**：`passlib 1.7.4` 与 `bcrypt 5.0.0` **不兼容**（passlib 读取已移除的 `bcrypt.__about__`，触发 72 字节报错），已弃用 passlib，改用**原生 bcrypt(rounds=12)**；`pyproject.toml` 中 `passlib[bcrypt]` 已替换为 `bcrypt>=4.1.0`。
>
> **M2 实现选择说明**：未直接改用 `langchain-postgres.PGVector`（其 `collection_id/cmetadata` schema 与现有 `documents` 表不兼容），改为把已验证的 SQL 工具包装为 LangChain `BaseRetriever`，零迁移成本且行为可对齐。
>
> **⚠️ 安全修复带来的行为变更**：`/api/knowledge/upload` 与 `/api/knowledge/delete` 现已要求 **admin 角色 token**。当前尚无登录接口（M5 提供），开发期可用 `python scripts/issue_token.py --role admin` 签发，请求头带 `Authorization: Bearer <token>`。

---

## 1. 项目名称与目标

### 1.1 名称

**weak-current-rag → LangChain/LangGraph 重构 + 前后端解耦 + 权限分级**（弱电领域智能问答系统升级）

### 1.2 目标

在**不破坏现有数据资产**（PostgreSQL 向量、MinIO 文档、Embedding 模型）的前提下，达成四类目标：

1. **编排标准化**：自研 Agent 编排 → LangGraph 状态图 + LCEL，消除手写 HTTP/JSON/RRF。
2. **通信实时化**：对话链路由 HTTP/SSE 升级为 **WebSocket 长连接**，支持双向收发与连接状态管理。
3. **业务解耦**：前后端职责清晰、接口边界明确，前端可独立演进、后端可独立扩容。
4. **权限分级**：严格区分**管理员**与**普通用户**两类页面与能力，补齐认证、授权、审计闭环。

### 1.3 成功判据（量化）

| 指标 | 目标 |
|------|------|
| API 兼容性 | 前端可平滑升级，旧 REST 接口保留降级通道 |
| 功能等价 | 7 阶段 RAG 流程行为一致 |
| 实时性 | WebSocket 首 token 延迟 ≤ 现状 SSE；断线 5s 内自动重连 |
| 权限隔离 | 普通用户访问管理员接口 100% 返回 403 |
| 代码量 | 编排层代码较现状减少约 40% |

---

## 2. 功能需求清单（优先级排序）

### P0 — 核心链路与实时通信

| 编号 | 需求 | 说明 |
|------|------|------|
| F1 | LLM 统一接入 | `ChatOpenAI` + `ChatAnthropic` 替换手写 httpx |
| F2 | 意图分类结构化输出 | `with_structured_output` 替换手写 Function Calling |
| F3 | 知识路由条件边 | `KnowledgeRouter` → `add_conditional_edges` |
| F4 | 混合检索标准化 | `PGVector` + `BM25Retriever` + `EnsembleRetriever`（RRF） |
| F5 | 重排序 | `CohereRerank` + 无 key 降级排序 |
| F6 | 联网兜底 | 平均分 `< 0.35` 走条件边联网，结果注入生成 |
| F7 | 回答生成（流式） | `ChatPromptTemplate` + LCEL + `astream` |
| F8 | 编排层替换 | `StateGraph` 取代 `orchestrator.py` |
| **F9** | **WebSocket 对话通道** | `/ws/chat` 长连接，替换 SSE 流式，支持双向 + 心跳 + 重连 |

### P1 — 业务解耦与权限体系

| 编号 | 需求 | 说明 |
|------|------|------|
| F10 | 前后端解耦 | 前端三层（视图/状态/通信）+ 后端三层（接入/业务/数据），接口契约化 |
| F11 | 用户与认证 | 用户表 + 角色字段（admin/user），JWT 认证，密码哈希 |
| F12 | 管理员-提示词管理 | 查看/修改系统提示词（意图分类、答案生成等），支持版本与回滚 |
| F13 | 管理员-文档入库 | 文档上传 + 切块策略选择 + 向量入库（复用现有 knowledge 能力 + 权限） |
| F14 | 管理员-用户信息 | 用户列表、注册时间、活跃度展示 |
| F15 | 管理员-行为监控 | 记录并展示用户行为（提问/上传/登录/删除等） |
| F16 | 管理员-对话查看与摘要 | 查看任意用户对话，一键 LLM 生成会话摘要 |
| F17 | 用户-会话自动保存 | 每次对话结束自动持久化 session |
| F18 | 用户-历史对话 | 查看历史列表 / 删除记录 / 重新进入历史恢复上下文 |
| F19 | 用户-个人资料 | 修改头像（MinIO 存储）、名称、密码 |

### P2 — 增强（本期不强制）

| 编号 | 需求 |
|------|------|
| F20 | 对话记忆（checkpointer 多轮上下文） |
| F21 | LangSmith 可观测性 |
| F22 | 查询改写（Multi-Query / HyDE） |
| F23 | RAGAS 评估体系 |

---

## 3. 技术方案与依赖项

### 3.1 WebSocket 实时通信方案

**选型**：FastAPI 原生 WebSocket（`from fastapi import WebSocket`），前端原生 `WebSocket` API。不引入 socket.io（其协议与 FastAPI 原生不兼容，需额外适配层）。

**S1 决策（2026-09-12 已确定）**：对话链路**全量使用 WebSocket**，并强制 **wss（TLS 加密）**：
- 生产环境经反向代理（Nginx）终止 TLS，`/ws/chat` 对外暴露为 `wss://`；
- 开发环境允许 `ws://localhost`；CSP 需同时放行 `ws:` 与 `wss:`（见 8.1 的 M1 项）；
- token 仍走首帧 `auth` 消息，叠加 wss 加密避免明文链路泄露；
- 因采用全量 WebSocket，S2 的健壮性措施（心跳/指数退避重连/幂等键）**由可选升级为 M4 必做项**。

**消息协议（JSON 帧）**：

客户端 → 服务端：

```json
{"type":"auth","token":"<JWT>"}                          // 连接后首帧认证
{"type":"message","query":"...","session_id":"..."}       // 提问
{"type":"cancel","session_id":"..."}                      // 取消生成
{"type":"ping","ts":1726128000}                           // 心跳
```

服务端 → 客户端：

```json
{"type":"auth_ok","user":"...","role":"user"}
{"type":"token","data":"六类"}                            // 流式 token
{"type":"done","answer":"...","references":[...],"from_web":false}
{"type":"error","message":"..."}
{"type":"pong","ts":1726128000}
```

**连接状态管理**：
- **心跳**：客户端每 30s 发 `ping`，服务端回 `pong`；服务端 60s 无消息判死，主动关闭。
- **重连**：前端指数退避（1s → 2s → 4s → 上限 30s），重连成功后重发认证帧。
- **连接池**：服务端 `ConnectionManager` 维护 `user_id → WebSocket` 映射，支持定向推送。
- **认证**：token 放**首帧 auth 消息**而非 URL query，避免 token 泄漏到访问日志。

**与 LangGraph 集成**：

```python
@router.websocket("/ws/chat")
async def chat_ws(ws: WebSocket):
    await ws.accept()
    token = await authenticate(ws)          # 首帧认证
    async for event in graph.astream({"query": q}, config={"configurable": {"thread_id": sid}}):
        for node, data in event.items():    # 流式 token 推送
            if delta := data.get("answer_delta"):
                await ws.send_json({"type":"token","data":delta})
    await ws.send_json({"type":"done","answer":full,...})
```

**降级通道**：保留 `/api/chat/ask`（非流式 REST）与 SSE 作为降级，WebSocket 不可用时自动回退。

### 3.2 前后端解耦与接口边界

**前端职责（React + TS）**：
- 视图层：`ChatPage / AdminPage / ProfilePage / HistoryPage / LoginPage`
- 状态层：Zustand（`userStore`、`sessionStore`、`chatStore`）
- 通信层：`api/client.ts`（REST）+ `ws/client.ts`（WebSocket）统一封装，上层不感知协议细节
- 路由层：React Router + 角色守卫（`RequireAuth` / `RequireAdmin`）

**后端职责（FastAPI + LangGraph）**：
- 接入层：REST 路由 + WebSocket handler + 鉴权中间件
- 业务层：LangGraph 编排、检索、生成、文档解析、摘要、行为日志
- 数据层：PostgreSQL（业务表 + 向量）、MinIO（对象存储）

**接口边界表**：

| 类型 | 端点 | 用途 | 权限 |
|------|------|------|------|
| REST | `POST /api/auth/login`、`/register` | 登录/注册 | 公开 |
| REST | `GET/PUT /api/user/profile` | 个人资料读写 | 登录用户 |
| REST | `GET/POST/DELETE /api/sessions/*` | 会话列表/保存/删除/进入 | 登录用户 |
| REST | `GET/PUT /api/admin/prompts` | 系统提示词管理 | admin |
| REST | `GET /api/admin/users` | 用户信息 | admin |
| REST | `GET /api/admin/behavior-logs` | 行为监控 | admin |
| REST | `GET /api/admin/conversations`、`POST .../summary` | 对话查看与摘要 | admin |
| REST | `POST /api/knowledge/upload` | 文档切块入库 | admin |
| WS | `/ws/chat` | 实时对话 | 登录用户 |

**数据交互方式**：REST 用 JSON + `Authorization: Bearer <JWT>`；WebSocket 用 JSON 帧 + 首帧认证。

### 3.3 权限体系设计

**数据库表（新增/改造）**：

```
users (id, username, password_hash, role, nickname, avatar_key, created_at)
  role ∈ {admin, user}；avatar_key 指向 MinIO 对象键

system_prompts (id, key, content, version, updated_by, updated_at)
  key ∈ {intent_classifier, answer_generator, summarizer}

user_behavior_logs (id, user_id, action, detail, ip, created_at)
  action ∈ {login, ask, upload, delete_session, update_profile}

chat_sessions (已有表，改造：新增 user_id 外键)
```

**鉴权中间件**：统一 `Depends(require_role("admin"))`，权限校验集中一处，不散落各 API。

**前端路由守卫**：`RequireAuth`（登录即可）+ `RequireAdmin`（校验 role），未授权重定向 `/login` 或提示无权限。

**提示词热更新**：LangGraph 节点从 `system_prompts` 表读取提示词（而非硬编码），管理员修改后带缓存失效，下次请求生效；保留版本号支持一键回滚。

### 3.4 架构映射（现有 → 目标，LangChain 部分）

| 现有文件 | 现状 | LangChain/LangGraph 目标 |
|----------|------|--------------------------|
| `services/llm_service.py` | httpx 手写 | `ChatOpenAI` + `ChatAnthropic` |
| `tools/vector_search.py` | SQL 直查 `<=>` | `PGVector.as_retriever` |
| `tools/keyword_search.py` | SQL `to_tsvector` | `BM25Retriever` |
| `tools/hybrid_search.py` | 手写 RRF | `EnsembleRetriever` |
| `tools/reranker.py` | httpx 调 Cohere | `CohereRerank` |
| `core/intent_classifier.py` | 手写 Function Calling | `with_structured_output` |
| `core/knowledge_router.py` | if-else 字典 | LangGraph 条件边 |
| `core/orchestrator.py` | 手写 7 段串行 | `StateGraph` |
| `api/chat.py` | SSE | WebSocket `/ws/chat` |

### 3.5 依赖项变更

**新增**：`langchain-core`、`langchain`、`langgraph`、`langchain-openai`、`langchain-anthropic`、`langchain-postgres`、`langchain-community`、`langchain-huggingface`(可选)、`langchain-cohere`(可选)、`langsmith`。

**保留**：FastAPI、uvicorn、pydantic、sqlalchemy、psycopg2、pgvector、fastembed、sse-starlette(降级)、boto3、PyMuPDF、python-docx、python-jose。

**说明**：WebSocket 用 FastAPI 原生能力，无需额外依赖；前端原生 `WebSocket`，无需 socket.io。

---

## 4. 测试用例

### 4.1 RAG 单元测试

| 用例 | 输入 | 预期输出 | 边界 |
|------|------|----------|------|
| T1 | "什么是六类网线？" | `intent_type=query`、`confidence≥0.5` | — |
| T2 | "超五类和六类哪个好？" | `intent_type=compare` | — |
| T3 | "水晶头怎么压接？" | `intent_type=operation` | — |
| T4 | "嗯嗯那个什么" | `confidence<0.3` → 澄清 | 无意义输入不抛异常 |
| T5 | `role=engineer` | keyword 置顶 | 角色覆盖默认路由 |
| T6 | 向量+关键词各命中 A/B | RRF 融合排序正确（k=60） | 按 id 去重 |
| T7 | 无 cohere key | 按原分排序截取 | — |
| T8 | 检索平均分 0.2 / 0.8 | 分别 `needs_web=true/false` | 阈值 0.35 |
| T9 | 命中本地 doc | 回答含 `[规范编号]` 引用 | — |

### 4.2 WebSocket 测试

| 用例 | 输入 | 预期输出 | 边界 |
|------|------|----------|------|
| T10 | 连接后发 `auth`+`message` | 逐 token 推流，最后 `done` | 未认证直接发 message → 拒绝 |
| T11 | 发送 `ping` | 收到 `pong` 且 ts 回显 | 60s 无心跳 → 服务端关闭 |
| T12 | 主动断开 | 前端触发重连（指数退避） | 重连后重新认证成功 |
| T13 | 生成中发 `cancel` | 停止生成，返回已生成部分 | 取消后状态一致 |

### 4.3 权限与业务测试

| 用例 | 输入 | 预期输出 |
|------|------|----------|
| T14 | 无 token 访问 `/api/admin/*` | 401 |
| T15 | 普通用户访问管理员接口 | 403 |
| T16 | 管理员访问全部接口 | 200 |
| T17 | 普通用户改自己资料 | 成功；改他人资料 → 403 |
| T18 | 对话结束 | session 自动保存（幂等，不重复插入） |
| T19 | 删除 / 重新进入历史对话 | 删除后列表消失；重进恢复上下文 |
| T20 | 管理员改提示词 | 新请求生效；回滚到旧版本成功 |
| T21 | 管理员生成会话摘要 | 返回结构化摘要，不落原始对话 |

### 4.4 边界与集成

- 知识库为空 / 检索零命中 → 正确触发联网兜底。
- `DEEPSEEK_API_KEY` 缺失 → 启动明确报错。
- 本地 Embedding 下载失败（网络受限）→ 可读错误 + 提示镜像。
- 多用户并发 WebSocket → `thread_id` 状态隔离，无串扰。
- 头像上传超限/非法类型 → 400 且不落库。

---

## 5. 里程碑与验收标准

| 里程碑 | 内容 | 验收标准 |
|--------|------|----------|
| **M0 基线确认** | 跑通现有项目，固化 API 契约快照 | 现有接口输出快照存档 |
| **M1 接入层替换** | LLM 换 LangChain，意图分类改结构化输出 | T1–T4 通过，`/ask` 与旧版一致 |
| **M2 检索层替换** | PGVector + BM25 + Ensemble + Rerank | T5–T9 通过，top-k 重合度 ≥ 90% |
| **M3 编排层替换** | StateGraph 取代 Orchestrator | T8–T9 通过，流式行为一致 |
| **M4 WebSocket 化** | `/ws/chat`（全量 + wss）+ 心跳 / 指数退避重连 / 幂等键；Nginx 终止 TLS | T10–T13 通过，`wss://` 握手成功 |
| **M5 解耦与权限** | 用户表/RBAC/提示词/行为日志/会话/资料，前后端分层 | T14–T21 通过 |
| **M6 增强收尾** | 对话记忆 + LangSmith + RAGAS，README/版本更新 | 全量回归 + `docker-compose up` 一键可跑 |

> 每里程碑完成即 Git 提交一次（本地仓库版本管理）。

---

## 6. 优化策略建议（供评估，可采纳可不采纳）

以下是我基于本项目现状提出的**更优替代方案**，均为「可选」，请按需采纳：

### S1. WebSocket vs SSE 的务实权衡（重点建议）

LLM 流式输出本质是**单向**的，真正需要双向的仅「取消生成」「未来多模态输入」两类场景。WebSocket 虽功能更强，但带来**心跳/重连/消息确认/代理穿透**四类额外复杂度，稳定性反而不如 SSE（EventSource 浏览器原生自动重连）。

**建议**：主链路仍用 SSE 传 token（更轻、穿透代理/CDN 更强），仅当确需「用户主动取消」「双向信令」时，用 WebSocket 或 HTTP 做控制信道。

> **决策（2026-09-12）**：已采纳**全量 WebSocket + wss 加密**。故 S2 的健壮性措施（心跳 / 指数退避重连 / 幂等键）**从「可选」提升为 M4 的必做项**。

### S2. WebSocket 必须配套的健壮性

- 断线重连用**指数退避 + 抖动**，避免雪崩。
- 消息加**序号/幂等键**，防止重连后重复消费。
- 服务端**连接上限 + 慢客户端踢出**，防止资源耗尽。

### S3. 提示词版本化 + 灰度

`system_prompts` 加 `version`，管理员改提示词前自动快照；支持对**部分用户灰度**新提示词做 A/B，量化效果后再全量，避免「改崩全网」。

### S4. 行为监控的隐私合规

对话原文属敏感数据。建议监控**行为元数据**（谁/何时/动作/耗时/是否命中兜底）而非存原始对话全文；若必须存对话（F16 需查看对话），则**脱敏 + 加密 + 明确告知 + 设保留期**，摘要只读不落库。

### S5. 会话保存复用 LangGraph checkpoint

LangGraph 自带 `thread_id + checkpointer`，会话状态应**复用 checkpoint**而非另存一份 messages，避免双写不一致。保存策略：流式**结束后一次性落库**（而非每 token 写库），失败重试幂等。

### S6. 权限用集中式 RBAC，不硬编码 role 散落各处

当前 admin/user 两角色用 `role` 字段足够，但**权限校验务必集中在中间件**（`require_role`），不要在每个 API 里 `if role == "admin"`。未来若加「审计员/运营」角色，可平滑升级为 RBAC 表。

### S7. 头像走 MinIO + 预签名 URL

复用现有 MinIO，头像存对象存储、DB 只存 `avatar_key`，避免 base64 存 DB 导致膨胀。

---

## 7. 改进测试建议

1. **WebSocket 自动化**：用 `TestClient.websocket_connect` 覆盖握手/收发/心跳；用 `websockets` 库做真实连接与断线重连；用 `pytest-asyncio` 驱动。
2. **权限矩阵测试**：表驱动方式穷举「无 token / user / admin × 每个端点」，断言 401/403/200。
3. **并发隔离测试**：多 `thread_id` 并发对话，断言状态不串（LangGraph 状态按 thread 隔离的关键验证）。
4. **契约测试**：用 OpenAPI 自动生成 TS 类型（`openapi-typescript`），保证前后端解耦后契约不破，前端改动即编译报错。
5. **RAGAS 评估**：引入 RAGAS（`faithfulness`、`answer_relevancy`、`context_precision`）量化检索/生成质量，补上 README「缺评估体系」TODO。
6. **埋点验证**：行为监控的关键 action 必须落在 `user_behavior_logs`，写一条「行为→日志」的断言测试。

---

## 8. 安全策略与风险修复

> 本节为**代码安全审计结论**，依据 OWASP Top 10 框架逐项排查现有代码与新方案，给出分级修复策略。修复项已对应到里程碑。

### 8.1 现有代码安全隐患（审计结论）

> **修复状态（2026-09-12）**：C1–C4 已修复并验证（见 v1.4 进度与 `scripts/verify_security.py`）；H1–H5 已修复并验证（见 v2.0 进度，`verify_security.py` 扩至 16 项）；M1–M7 待处理。

#### Critical — 必须修复

| # | 隐患 | 位置 | 风险 | 修复策略 |
|---|------|------|------|----------|
| C1 | 弱 JWT 密钥硬编码默认值 | `settings.py:43` `jwt_secret_key="your-secret-key-change-in-production"` | 攻击者伪造任意令牌（含 admin） | 生产强制注入 `JWT_SECRET_KEY`；启动时检测默认值即拒绝启动 |
| C2 | 匿名访问放行 | `auth.py:22-24` `if credentials is None: return None` | 无凭证也能通过鉴权依赖，越权访问受保护接口 | 无凭证直接抛 401，禁止返回 None |
| C3 | 上传/删除接口缺有效鉴权 | `knowledge.py:15`（upload 无鉴权）、`:103`（delete 依赖失效的 verify_token） | 匿名上传文档、匿名删除任意文档 | 全部挂 `Depends(require_role("admin"))` |
| C4 | 弱数据库 / MinIO 默认凭证 | `settings.py:11,14-15`（`user:password`、`minioadmin/minioadmin123`） | 使用 MinIO 官方默认凭证，易被接管 | 强制环境变量注入；docker-compose 改用 secrets；禁止默认值 |

#### High — 应当修复

| # | 隐患 | 位置 | 风险 | 修复策略 |
|---|------|------|------|----------|
| H1 | 存储型 XSS | `ChatPage.tsx:24,179`：`marked.parse` 无消毒 + `dangerouslySetInnerHTML` | 联网搜索/文档内容含 `<script>` 或 `onerror` 即执行 | 引入 `dompurify`，`DOMPurify.sanitize(marked.parse(...))` 后再注入 |
| H2 | 路径遍历 | `knowledge.py:24` `file_path = f"uploads/{uuid}_{file.filename}"`，filename 未 sanitize | 文件名含 `../`、绝对路径可越界读写 | `os.path.basename` + 扩展名白名单 + 存储 key 用纯 uuid |
| H3 | 提示词注入 | `response_builder.py`、`intent_classifier.py`：query/文档直接进 prompt | 文档或 query 诱导 LLM 泄露系统提示词、越权 | 系统提示词加固（声明数据边界）；检索片段加来源隔离标记；输出过滤 |
| H4 | 无速率限制 | `chat.py`、`knowledge.py` 全接口 | 刷 LLM API 成本、资源耗尽 DoS | 加限流中间件（登录用户 + IP 双维度，如 20 req/min） |
| H5 | tsquery 语法注入 | `keyword_search.py:16` 直接拼 `&` 进 `to_tsquery` | 恶意 tsquery 特殊字符（`! | ( ) : *`）致报错或逻辑注入 | 转义特殊字符，或改用 jieba 分词（README 已规划） |

#### Medium — 建议修复

| # | 隐患 | 位置 | 风险 | 修复策略 |
|---|------|------|------|----------|
| M1 | CSP 阻断 WebSocket | `main.py:29` `default-src 'self'` | 新方案 WebSocket（ws://）被 CSP 拦截 | CSP 增补 `connect-src 'self' ws:// wss://` |
| M2 | 错误信息泄露 | 各 tool `except Exception as e: return str(e)` | 泄露 SQL 错误、文件路径、内部结构 | 生产统一 500，细节仅入日志 |
| M3 | token 存储位置待定 | 前端登录态 | localStorage 存 token 易被 XSS 窃取 | HttpOnly + Secure + SameSite Cookie，或短时效 token + refresh |
| M4 | 知识库投毒 | 文档入库无审核 | 恶意文档污染检索与生成 | 管理员审核 + 来源标记 + 入库内容检测 |
| M5 | 密钥日志泄露 | `llm_service.py` 请求含 Authorization header | 请求日志误录 API Key | 日志脱敏，禁用 header 记录 |
| M6 | 安全头不完整 | `main.py:26-30` | 缺 HSTS、Permissions-Policy、Referrer-Policy | 补齐安全头 |
| M7 | JWT 无声明校验 | `auth.py:19` 仅 encode exp | 无 `sub`/`role`/`aud` 校验，令牌与用户绑定弱 | 签发时写入 `sub`/`role`，校验时强制断言 |

### 8.2 新方案安全设计（WebSocket + 权限体系）

1. **WebSocket 认证**：token 走首帧 `auth` 消息（不进 URL query，防日志泄漏）；连接后 5s 内未认证强制断开，防未授权连接占资源。
2. **授权隔离**：WS handler 内按 `role` 拒绝越权；后端统一 `require_role("admin")` 集中校验，前端 `RequireAuth/RequireAdmin` 路由守卫仅作体验、不作为安全边界。
3. **密码安全**：bcrypt `cost=12+`；登录失败锁定（5 次 / 15 分钟）；JWT 短时效（≤30min）+ refresh token 分离。
4. **头像上传**：类型白名单（jpg/png/webp）+ 大小上限（≤2MB）+ 文件魔术字节校验，直传 MinIO，DB 仅存 `avatar_key`。
5. **行为监控脱敏**：仅记行为元数据（谁/何时/动作/耗时）；对话原文加密存储 + 设保留期 + 明确告知用户。
6. **管理员提示词变更审计**：改提示词记 `updated_by + version`，支持回滚，防内部滥用。

### 8.3 安全加固清单（里程碑归属）

| 加固项 | 归属里程碑 |
|--------|-----------|
| JWT 密钥默认值拒绝启动（C1） | M0 |
| 匿名访问拒绝 + 接口鉴权（C2/C3） | M5 |
| 弱凭证强制注入（C4） | M0 |
| XSS 消毒 dompurify（H1） | M5 |
| 上传白名单 + 路径 sanitize（H2） | M5 |
| 限流中间件（H4） | M5 |
| 提示词注入防护（H3） | M3 |
| CSP 兼容 WebSocket（M1） | M4 |
| 密码策略 + 登录锁定 + token 刷新（M3） | M5 |
| 日志脱敏（M5） | M1 |
| 安全头补齐（M6） | M0 |
| 知识库投毒审核（M4） | M5 |

---

## 9. 文档存放位

| 文档 | 路径 |
|------|------|
| 本开发计划 | `weak-current-rag/docs/langchain-migration-plan.md` |
| 迁移后架构说明 | `weak-current-rag/README.md`（更新架构概览） |
| API 契约快照（M0 产出） | `weak-current-rag/docs/api-contract-snapshot.md` |
| WebSocket 协议定义 | `weak-current-rag/docs/ws-protocol.md` |
| 各里程碑变更 | `weak-current-rag/CHANGELOG.md` |

---

## 附：风险与对策

| 风险 | 影响 | 对策 |
|------|------|------|
| DeepSeek 非官方 OpenAI 兼容差异 | 意图分类行为偏差 | M1 对照测试，保留旧实现 fallback |
| `langchain-postgres` 与现有手建表不兼容 | 检索接入需映射 | 用 `connection` 直连现有 `documents` 表，不动 DDL |
| WebSocket 稳定性（代理/重连） | 消息丢失 | 心跳 + 重连 + 幂等键，SSE 作降级通道 |
| 对话内容隐私风险 | 合规问题 | 脱敏 + 加密 + 保留期 + 明确告知 |
| LangGraph 版本 API 变动快 | 示例失效 | 锁定主版本，不写死小版本号 |
