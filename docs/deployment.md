# 部署手册

> 更新时间：2026-09-12 ｜ 默认零依赖本地部署，生产可选 PostgreSQL + MinIO

## 1. 前置要求

| 组件 | 版本 | 说明 |
|------|------|------|
| Python | 3.11+ | 后端 |
| Node.js | 18+ | 前端 |
| DeepSeek API Key | — | 仅问答生成需要；上传/检索/权限无需 |

> 零依赖模式下**无需** Docker / PostgreSQL / pgvector / MinIO。

## 2. 本地零依赖部署（推荐）

### 2.1 一键启动（Windows）

```powershell
# 1. 配置环境变量
cd backend
copy .env.example .env
# 编辑 .env，填入 DEEPSEEK_API_KEY（仅问答生成需要）

# 2. 创建管理员（注册接口只能创建普通用户）
python scripts/create_admin.py --username admin --password "Your-Str0ng-Pass"

# 3. 一键启动（venv → 依赖 → 自检 → 前后端）
cd ..
.\start.ps1
```

### 2.2 手动启动（Linux / macOS）

```bash
python -m venv backend/.venv && source backend/.venv/bin/activate
pip install -e ./backend
cd backend
python scripts/check_env.py      # 环境自检（应全部 PASS）
python scripts/create_admin.py --username admin --password "Your-Str0ng-Pass"
uvicorn app.main:app --host 127.0.0.1 --port 8000

# 另开终端启动前端
cd ../frontend && npm install && npm run dev
```

### 2.3 访问

- 前端：http://localhost:5173
- API 文档：http://localhost:8000/docs
- 健康检查：http://localhost:8000/api/health

## 3. 生产部署（PostgreSQL + pgvector + MinIO）

> ⚠️ 仅当需要大规模数据 / 高并发时才切换；默认零依赖已足够开发与演示。

### 3.1 配置

```bash
# backend/.env
DB_BACKEND=postgres
DATABASE_URL=postgresql://rag_user:Str0ng_Pass@db:5432/rag
STORAGE_BACKEND=minio
MINIO_ENDPOINT=minio:9000
MINIO_ACCESS_KEY=...
MINIO_SECRET_KEY=...
MINIO_BUCKET=rag-docs
ENVIRONMENT=production
JWT_SECRET_KEY=<32位以上随机密钥>
```

### 3.2 容器化启动

```powershell
.\start-docker.ps1   # Docker Compose 一键启动
```

> `ENVIRONMENT=production` 会强制校验：JWT 密钥 ≥32 字符、DB/MinIO 凭证非默认值，否则**拒绝启动**。

## 4. 环境自检

```bash
cd backend && python scripts/check_env.py
```

自检项：依赖完整性、SQLAlchemy 方言、SQLite 建表、本地对象存储、Embedding（首次会下载模型）、服务连通性（PG/MinIO，仅生产模式）。

## 5. 常见问题

### 5.1 Embedding 模型下载失败（Windows）

现象：`onnxruntime NoSuchFile`。根因：huggingface_hub 建符号链接失败且未回退复制。
已内置修复（`HF_HUB_DISABLE_SYMLINKS=1`）。若仍失败，检查网络能否访问 `hf-mirror.com`。

### 5.2 pip 安装失败（清华镜像 403）

```bash
pip install -e ./backend -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com
```

### 5.3 问答返回「未配置 LLM API Key」

上传/检索不需要 Key，但**问答生成**需要。在 `backend/.env` 设置 `DEEPSEEK_API_KEY` 后重启。

## 6. 数据目录

| 路径 | 内容 |
|------|------|
| `backend/data/rag.db` | SQLite 数据库（表数据） |
| `backend/data/blobs/` | 本地对象存储（文件） |
| `backend/data/checkpoints.db` | LangGraph 对话记忆 |
| `backend/uploads/` | 上传临时文件（解析后清理） |

> 所有数据目录已被 `.gitignore` 忽略，升级代码不会覆盖数据。
