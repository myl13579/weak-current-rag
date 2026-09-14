# 运维手册

> 更新时间：2026-09-12 ｜ 覆盖日常运维、监控、故障排查、安全与备份

## 1. 日常运维

### 1.1 启动 / 停止

```powershell
# 启动（一键：venv → 依赖 → 自检 → 前后端）
.\start.ps1

# 停止：Ctrl+C 终止前端 dev server 与后端 uvicorn
```

### 1.2 健康检查

```bash
curl http://localhost:8000/api/health
# → {"status": "ok", "version": "0.1.0"}
```

### 1.3 用户与权限管理

```bash
# 创建管理员（注册接口只能创建普通用户，防提权）
python scripts/create_admin.py --username admin --password "Str0ng-Pass"

# 开发期签发临时 token（无 HTTP 后门）
python scripts/issue_token.py --role admin --sub <user_id>
```

## 2. 监控

### 2.1 行为审计（管理员控制台）

管理员登录后进入「管理控制台」，可查看：

- **行为日志**：谁 / 何时 / 做了什么动作 / IP（`/api/admin/behavior-logs`）
- **用户列表**：含会话数（活跃度参考）
- **会话查看**：跨用户查看任意会话 + LLM 摘要

### 2.2 LangSmith 可观测性（可选）

在 `backend/.env` 设置后，每次问答的完整调用链路（意图分类 → 检索 → 生成）会上报到 LangSmith：

```bash
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=...
LANGSMITH_PROJECT=weak-current-rag
```

### 2.3 日志

- 业务日志：标准 `logging`，异常统一 `logger.exception` 记录完整堆栈（仅服务端，不外泄）。
- 安全：`config/logging.py` 已抑制 httpx/openai 等库的 DEBUG 日志，并对 `Bearer`/`x-api-key`/`api_key`/`password` 做脱敏。

## 3. 故障排查

| 现象 | 排查步骤 |
|------|---------|
| 环境起不来 | `python scripts/check_env.py` 逐项看 FAIL |
| 上传报 400 | 检查扩展名白名单（pdf/docx/doc/txt/md）、大小 ≤20MB |
| 问答报 503 | 未配置 `DEEPSEEK_API_KEY` |
| 问答报 502 | LLM 上游不可达（网络 / Key 失效），查服务端日志 |
| 请求被 429 | 触发限流（20 次/分钟），等 `Retry-After` 秒后重试 |
| Embedding 报 NoSuchFile | 见部署手册 5.1，已内置符号链接修复 |
| 多轮记忆失效 | 检查 `backend/data/checkpoints.db` 是否可写 |
| 管理员被降级/改密后仍能用旧令牌 | 已默认修复：特权接口回查 DB（`VERIFY_ROLE_AGAINST_DB`，默认 `true`）。若为签发「不存在的 sub」的联调令牌而设为 `false`，则此保护关闭 |

## 4. 验证与回归

```bash
cd backend
python scripts/check_env.py          # 环境自检
python scripts/e2e_smoke.py          # 端到端（含 RAG 链路 + 权限 + IDOR）
python scripts/verify_migration.py   # 迁移验证（17 项）
python scripts/verify_security.py    # 安全验证（21 项，C/H/M 全部）
python scripts/verify_ws.py          # WebSocket 验证
python scripts/verify_m5.py          # 权限体系验证
```

> 发版前应全量回归，全部 `exit=0` 方可发布。

## 5. 安全运维

### 5.1 生产必做

- 设置 `ENVIRONMENT=production`（强制校验弱密钥/弱凭证，拒绝启动）
- `JWT_SECRET_KEY` 用 ≥32 字符随机值
- 更换默认 `DATABASE_URL` / `MINIO_SECRET_KEY`

### 5.2 数据保护

- 密码：bcrypt(rounds=12)，永不落明文。
- 会话：按 user_id 隔离（IDOR 防护）。
- 行为日志：仅元数据，不含对话原文。
- 上传：扩展名白名单 + 纯 uuid 存储名（防路径遍历）+ 大小上限。

### 5.3 提示词管理审计

提示词变更走版本化（`prompt_history` 表），记录 `updated_by` + 版本号，可回滚、可追溯。

## 6. 备份与恢复

| 数据 | 备份方式 |
|------|---------|
| SQLite（表数据） | 复制 `backend/data/rag.db` |
| 对象存储（文件） | 复制 `backend/data/blobs/` |
| 对话记忆 | 复制 `backend/data/checkpoints.db` |
| 上传临时文件 | 无需备份（`backend/uploads/`） |

> 停机备份最稳妥：停止服务后复制上述目录即可完整恢复。

## 7. 性能参考

| 环节 | 说明 |
|------|------|
| 限流 | 内存滑动窗口，20 次/分钟/用户（或 IP），多实例需换 Redis |
| 向量检索 | SQLite 应用层余弦（小数据量）；生产用 pgvector IVFFlat |
| Embedding | 本地 bge-small-zh-v1.5（512 维，首次下载约 90MB） |
| 对话记忆 | checkpointer 存 SQLite，随会话增长，可定期 prune |
| 权限校验 | 特权接口每次回查 DB 校验主体/角色/改密时间（默认开启），角色变更与改密即时生效；普通接口不承担该查询 |
