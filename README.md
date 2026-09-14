# WeakCurrent RAG — 弱电智能问答系统

基于 RAG（Retrieval-Augmented Generation）的弱电领域智能问答系统，支持综合布线、安防监控、楼宇自控等弱电子领域的知识检索与问答。

[![Python](https://img.shields.io/badge/Python-3.11+-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.109+-green.svg)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-18-61dafb.svg)](https://react.dev/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16+pgvector-336791.svg)](https://www.postgresql.org/)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

## 架构概览

```
用户提问
  │
  ▼
┌─────────────────┐
│ 1. 意图分类      │  LLM Function Calling → 角色 + 意图 + 置信度
└────────┬────────┘
         ▼
┌─────────────────┐
│ 2. 知识路由      │  按意图选择检索策略（向量/关键词/混合）
└────────┬────────┘
         ▼
┌─────────────────┐
│ 3. 混合检索      │  向量语义 + 关键词精确 → RRF 融合
└────────┬────────┘
         ▼
┌─────────────────┐
│ 4. 重排序        │  Cohere Cross-Encoder 精排（可选）
└────────┬────────┘
         ▼
┌─────────────────┐
│ 5. 联网兜底      │  平均分 < 阈值 → Bing 搜索
└────────┬────────┘
         ▼
┌─────────────────┐
│ 6. 回答生成      │  角色化 Prompt → DeepSeek/Claude → 流式 SSE
└────────┬────────┘
         ▼
┌─────────────────┐
│ 7. 引用打标      │  来源、分数、文件 → 前端展示
└─────────────────┘
```

## 核心特性

- **意图驱动路由**：根据用户问题意图（查询/对比/操作/澄清）自动切换检索策略
- **混合检索**：向量语义搜索 + 关键词精确搜索，RRF 融合排序
- **本地 Embedding**：BAAI/bge-small-zh-v1.5，无需 GPU，无需 API Key
- **角色化响应**：普通用户/工程师/设计师/管理者四种角色，不同回答风格
- **联网兜底**：知识库无法覆盖时自动 Bing 搜索
- **流式输出**：WebSocket 实时逐字输出（心跳 + 断线指数退避重连）
- **多轮对话记忆**：LangGraph checkpointer（SQLite 持久化）+ `add_messages` 自动累积上下文
- **权限体系**：JWT 认证 + 管理员/普通用户 RBAC，行为日志审计
- **管理员控制台**：提示词版本化管理（热更新 + 回滚）、用户/会话/行为监控
- **提示词热更新**：管理员改提示词即时生效，无需重启
- **安全加固**：XSS 消毒、路径遍历防护、提示词注入防护、限流、SQL 注入防护
- **多种分块策略**：按章节/段落/固定长度（按字符）切分，适配规范文档和技术方案

## 技术栈

| 层级 | 技术 |
|------|------|
| 后端框架 | FastAPI (Python 3.11+) |
| 前端框架 | React 18 + TypeScript + Ant Design 5 |
| 状态管理 | Zustand |
| 构建工具 | Vite 5 |
| 数据库 | SQLite（零依赖默认） / PostgreSQL 16（生产） |
| 向量检索 | 应用层余弦相似度（SQLite） / pgvector IVFFlat（PostgreSQL） |
| 对象存储 | 本地文件系统（零依赖默认） / MinIO S3 兼容（生产） |
| 编排框架 | LangGraph（状态图编排 + checkpointer 对话记忆）+ LangChain（LCEL、检索组件） |
| 实时通信 | WebSocket（`/ws/chat`，wss 加密，心跳 + 指数退避重连） |
| 对话记忆 | LangGraph checkpointer（AsyncSqliteSaver，SQLite 持久化，零外部服务） |
| LLM | DeepSeek (deepseek-chat)，支持 Claude 备选 |
| Embedding | BAAI/bge-small-zh-v1.5 (本地，512 维) |
| 重排序 | Cohere rerank-multilingual-v3.0 (可选) |
| 文档解析 | PyMuPDF (PDF) + python-docx (Word) |

## 快速开始

### 方式一：本地零依赖启动（推荐，无需 Docker）

前置要求：Python 3.11+、Node.js 18+、DEEPSEEK_API_KEY（仅问答生成需要；上传与检索不需要）

```powershell
# Windows 一键启动
.\start.ps1
```

```bash
# Linux / macOS 手动启动
python -m venv backend/.venv && source backend/.venv/bin/activate
pip install -e ./backend
cd backend && python scripts/check_env.py      # 环境自检
uvicorn app.main:app --host 127.0.0.1 --port 8000
cd ../frontend && npm install && npm run dev
```

默认使用 **SQLite + 本地文件存储 + 应用层向量检索**（`DB_BACKEND=sqlite`、`STORAGE_BACKEND=local`），
**无需 PostgreSQL / pgvector / MinIO**，clone 后即可运行。

首次使用需创建管理员账号（注册接口只能创建普通用户）：

```bash
cd backend
python scripts/create_admin.py --username admin --password "Your-Str0ng-Pass"
```

访问：前端 http://localhost:5173 ｜ API 文档 http://localhost:8000/docs

### 方式二：容器化部署（PostgreSQL + pgvector + MinIO）

```powershell
.\start-docker.ps1
```

需先在 `backend/.env` 中设置 `DB_BACKEND=postgres`、`STORAGE_BACKEND=minio`。

### 添加知识库文档

1. 打开前端 → 知识库管理
2. 上传弱电相关文档（支持 PDF / Word / TXT / Markdown）
3. 选择分块策略后系统自动解析、向量化、入库

## 项目结构

```
weak-current-rag/
├── docker-compose.yml
├── start.sh / start.ps1
├── docs/                        # 示例文档
│   ├── 01-综合布线系统基础知识.md
│   ├── 01-综合布线系统技术规范.pdf
│   ├── 02-智能弱电系统工程设计规范.md
│   └── 03-安防监控系统施工技术交底.docx
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI 入口
│   │   ├── config/settings.py   # 全局配置
│   │   ├── api/                 # chat.py, knowledge.py
│   │   ├── core/                # orchestrator, intent_classifier, knowledge_router, retriever_agent, response_builder
│   │   ├── services/            # embedding, llm_service, storage
│   │   ├── tools/               # doc_parser, vector_search, keyword_search, hybrid_search, reranker, web_search
│   │   ├── models/schemas.py    # 数据模型
│   │   └── middleware/auth.py   # JWT 认证
│   ├── .env.example
│   ├── pyproject.toml
│   └── Dockerfile
└── frontend/
    ├── src/
    │   ├── pages/               # ChatPage, KnowledgePage, HistoryPage
    │   ├── hooks/               # useChat, useChatStream
    │   ├── api/client.ts        # API 请求封装
    │   └── store/chatStore.ts   # 状态管理
    └── Dockerfile
```

## API 接口

| 端点 | 方法 | 说明 | 权限 |
|------|------|------|------|
| `/api/chat/ask` | POST | 非流式问答 | 登录 |
| `/api/chat/stream` | GET | SSE 流式问答 | 登录 |
| `/ws/chat` | WS | WebSocket 流式问答（主链路） | 首帧认证 |
| `/api/auth/register` | POST | 注册（仅普通用户） | 公开 |
| `/api/auth/login` | POST | 登录 | 公开 |
| `/api/user/profile` | GET/PUT | 个人资料 | 登录 |
| `/api/user/avatar` | POST | 头像上传 | 登录 |
| `/api/sessions` | GET/POST/DELETE | 会话 CRUD | 登录 |
| `/api/knowledge/upload` | POST | 上传文档 | admin |
| `/api/knowledge/list` | GET | 文档列表 | 登录 |
| `/api/knowledge/delete` | DELETE | 删除文档 | admin |
| `/api/admin/users` | GET | 用户列表 | admin |
| `/api/admin/behavior-logs` | GET | 行为日志 | admin |
| `/api/admin/prompts` | GET/PUT | 提示词管理（含历史/回滚） | admin |
| `/api/admin/conversations` | GET | 会话查看与摘要 | admin |
| `/api/health` | GET | 健康检查 | 公开 |

## 配置说明

所有配置通过环境变量管理，详见 `backend/.env.example`：

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `LLM_PROVIDER` | LLM 提供商 | `deepseek` |
| `DEEPSEEK_API_KEY` | DeepSeek API Key | 必填 |
| `EMBEDDING_PROVIDER` | Embedding 方式 | `local`（无需 API Key） |
| `WEB_SEARCH_PROVIDER` | 联网搜索方式 | `direct`（免费） |
| `CHUNK_SIZE` | 分块大小 | `1024` |
| `TOP_K` | 检索返回数 | `5` |
| `DROP_THRESHOLD` | 联网兜底阈值 | `0.35` |

## 已知问题 & 改进路线图

### 高优先级

- [ ] **中文分词**：当前关键词检索使用 PostgreSQL `to_tsvector('simple')`，中文分词不生效。计划引入 `pg_jieba` 或 jieba 分词
- [ ] **IVFFlat → HNSW**：向量索引升级，提升大规模数据的检索精度和速度

### 中优先级

- [ ] **查询改写**：HyDE / Multi-Query 提升模糊查询的召回率
- [ ] **本地重排序**：bge-reranker-v2-m3 作为 Cohere 的免费 fallback
- [ ] **语义分块**：基于 embedding 相似度的智能切分
- [ ] **用户反馈**：点赞/点踩 + 隐式反馈采集
- [ ] **HttpOnly Cookie 认证**：token 由 localStorage 升级为 HttpOnly + SameSite Cookie（需配套改造 WS 首帧认证）

### 低优先级

- [ ] **缓存层**：Embedding 缓存 + 语义缓存 (GPTCache)
- [ ] **Prompt 优化**：Few-shot + Chain-of-Thought
- [ ] **A/B 测试框架**：检索策略效果对比

> ✅ 已完成（M5/M6）：对话记忆（checkpointer）、RAGAS 评估体系（`scripts/evaluate_ragas.py`）、
> LangSmith 可观测性（`LANGSMITH_*` 环境变量）、权限体系、安全加固（C1-C4 / H1-H5 / M1-M7）。

## 项目文档

| 文档 | 内容 |
|------|------|
| [接口文档](docs/api.md) | 全部 REST/WS 端点、请求响应示例、错误码 |
| [数据库设计](docs/database.md) | 7 张表结构、ER 关系、双后端方言适配 |
| [部署手册](docs/deployment.md) | 零依赖本地部署 + 生产部署 + 常见问题 |
| [运维手册](docs/operations.md) | 监控、故障排查、安全运维、备份恢复 |
| [WebSocket 协议](docs/ws-protocol.md) | 帧格式、时序、关闭码、重连 |
| [迁移计划](docs/langchain-migration-plan.md) | LangChain/LangGraph 迁移的完整规划与进度 |

## License

MIT License
