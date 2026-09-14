# 接口文档（API Reference）

> 更新时间：2026-09-12 ｜ 适用版本：v2.1（M6 增强收尾后）

## 1. 认证方式

除公开接口外，所有接口需携带 JWT：

```
Authorization: Bearer <token>
```

- token 由 `/api/auth/login` 或 `/api/auth/register` 返回，有效期默认 30 分钟（`ACCESS_TOKEN_EXPIRE_MINUTES`）。
- 角色字段 `role` 写入 JWT：`admin`（管理员）｜ `user`（普通用户）。
- **特权接口会回查数据库校验主体与角色**（`VERIFY_ROLE_AGAINST_DB`，默认开启）：
  角色被变更（降级/提权）后，**旧令牌立即失效**并返回 401，而不是等令牌自然过期；
  改密同理（`password_changed_at` 晚于令牌 `iat` 即拒绝）。仅当需要签发「不存在的
  sub」的联调令牌时才显式设为 `false`。
- WebSocket 认证不走 header，而是连接后首帧 `auth` 消息（见 `docs/ws-protocol.md`）。

## 2. 端点总览

### 认证

| 方法 | 路径 | 权限 | 说明 |
|------|------|------|------|
| POST | `/api/auth/register` | 公开 | 注册（仅创建普通用户，不接受 role 参数防提权） |
| POST | `/api/auth/login` | 公开 | 登录，返回 token + user |

### 用户

| 方法 | 路径 | 权限 | 说明 |
|------|------|------|------|
| GET | `/api/user/profile` | 登录 | 获取个人资料 |
| PUT | `/api/user/profile` | 登录 | 修改昵称/密码 |
| POST | `/api/user/avatar` | 登录 | 上传头像（jpg/png/webp，≤2MB，魔术字节校验） |
| GET | `/api/user/avatar` | 登录 | **读取当前用户头像**，返回图片二进制（未设置 → 404） |

> 头像读取接口需要 `Authorization` 头，因此**不能**直接写进 `<img src>`：浏览器不会
> 为图片请求带上 Bearer 令牌，而把 token 放进 URL 会落进访问日志。前端经
> `frontend/src/hooks/useAvatarUrl.ts` 带鉴权拉取 Blob 后以 objectURL 渲染。
> 重新上传会生成新的 `avatar_key`，旧对象由服务端清理。

### 会话

| 方法 | 路径 | 权限 | 说明 |
|------|------|------|------|
| GET | `/api/sessions` | 登录 | 会话列表（不含消息体） |
| POST | `/api/sessions` | 登录 | 保存会话（幂等 UPSERT） |
| GET | `/api/sessions/{id}` | 登录 | 会话详情（含消息） |
| DELETE | `/api/sessions/{id}` | 登录 | 删除会话（IDOR 防护：仅本人） |

### 问答

| 方法 | 路径 | 权限 | 说明 |
|------|------|------|------|
| POST | `/api/chat/ask` | 登录 | 非流式问答（`query`/`role`/`session_id`） |
| GET | `/api/chat/stream` | 登录 | SSE 流式问答 |
| WS | `/ws/chat` | 首帧认证 | WebSocket 流式问答（主链路） |

### 知识库

| 方法 | 路径 | 权限 | 说明 |
|------|------|------|------|
| POST | `/api/knowledge/upload` | admin | 上传文档（pdf/docx/txt/md，≤20MB） |
| GET | `/api/knowledge/list` | 登录 | 文档列表（按文件名聚合） |
| DELETE | `/api/knowledge/delete?filename=` | admin | 删除文档 + 向量 + 物理文件 |

### 管理员

| 方法 | 路径 | 权限 | 说明 |
|------|------|------|------|
| GET | `/api/admin/users` | admin | 用户列表（含会话数） |
| GET | `/api/admin/behavior-logs` | admin | 行为日志（可按 user_id 过滤） |
| GET | `/api/admin/prompts` | admin | 提示词列表 |
| PUT | `/api/admin/prompts/{key}` | admin | 更新提示词（产生新版本） |
| GET | `/api/admin/prompts/{key}/history` | admin | 提示词版本历史 |
| POST | `/api/admin/prompts/{key}/rollback` | admin | 回滚到指定版本 |
| POST | `/api/admin/prompts/{key}/reset` | admin | 恢复默认值 |
| GET | `/api/admin/conversations` | admin | 跨用户会话列表 |
| GET | `/api/admin/conversations/{id}` | admin | 任意会话详情 |
| POST | `/api/admin/conversations/{id}/summary` | admin | LLM 生成会话摘要（只读返回，不落库） |

### 其他

| 方法 | 路径 | 权限 | 说明 |
|------|------|------|------|
| GET | `/api/health` | 公开 | 健康检查 |

## 3. 请求/响应示例

### 登录

```http
POST /api/auth/login
Content-Type: application/json

{"username": "admin", "password": "Your-Str0ng-Pass"}
```

```json
200 OK
{
  "token": "eyJhbGciOiJIUzI1NiIs...",
  "user": {"id": "abc123", "username": "admin", "role": "admin", "nickname": "admin"}
}
```

### 注册（重复用户名 → 400，弱密码 → 400）

```http
POST /api/auth/register
{"username": "zhangsan", "password": "Passw0rd!", "nickname": "张三"}
```

### 非流式问答

```http
POST /api/chat/ask
Authorization: Bearer <token>

{"query": "综合布线包含哪些子系统？", "role": "user", "session_id": "sess-1"}
```

```json
200 OK
{
  "answer": "综合布线系统通常包含工作区、水平、垂直干线、设备间、管理间和建筑群六个子系统。",
  "references": [
    {
      "id": "chunk_xxx_0",
      "content": "……（片段前 300 字）",
      "score": 0.86,
      "source": "local",
      "title": "综合布线系统基础知识",
      "filename": "01-综合布线系统基础知识.md"
    }
  ],
  "intent": {"role": "user", "intent_type": "query", "entities": [], "confidence": 0.92},
  "from_web": false,
  "needs_clarification": false
}
```

> `references[].source` 只有两种语义值：`local`（本地知识库）/ `web`（联网搜索）。
> 出于信息隐藏考虑，**不返回**服务器内部存储路径（如 `uploads/<uuid>.pdf`）；
> 引用项也不含内部 `metadata` 字段。`intent` 为 `null` 表示本轮未得到意图分类结果。
>
> WebSocket `done` 帧与 SSE `done` 事件均返回**同一结构**（含 `intent`）。

### 上传文档

```http
POST /api/knowledge/upload
Authorization: Bearer <token>
Content-Type: multipart/form-data

file=规范.pdf & strategy=paragraph & chunk_size=1024 & chunk_overlap=128
```

- `strategy` 仅接受 `chapter` / `paragraph` / `fixed_token`（非法值返回 422）。
- `chunk_size` / `chunk_overlap` 单位是**字符**（`64 ≤ chunk_size ≤ 4096`、
  `0 ≤ chunk_overlap ≤ 1024`，且重叠必须小于块大小）。

```json
200 OK
{
  "status": "success",
  "chunks": 42,
  "replaced_chunks": 40,
  "filename": "规范.pdf",
  "strategy": "paragraph",
  "files_cleaned": 1
}
```

> `replaced_chunks` / `files_cleaned` 描述本次上传替换掉的旧版本：**替换范围是
> 「同一上传者 + 同名文件」**，不同用户上传同名文档互不影响（原实现按文件名
> 全局删除会互相顶掉）。`files_cleaned` 为随之清理的旧物理文件数量。
> `chunk_size` / `chunk_overlap` 的单位是**字符**而非 token（前端界面与 README 已同步措辞）。

### 更新提示词

```http
PUT /api/admin/prompts/answer_generator
Authorization: Bearer <token>

{"content": "你是弱电助手，回答时……"}
```

```json
200 OK
{
  "key": "answer_generator",
  "content": "你是弱电助手，回答时……",
  "default_content": "你是弱电领域智能助手。回答时遵循：……",
  "version": 3,
  "updated_by": "admin-uid",
  "updated_at": "2026-09-14 09:20:00",
  "is_overridden": true
}
```

> `update` / `rollback` / `reset` 三个动作返回**同一结构**（与 `GET /api/admin/prompts`
> 的元素一致），便于前端直接复用同一份类型。`reset` 对未知 key 返回 404。

## 4. 错误码约定

| 状态码 | 含义 |
|--------|------|
| 400 | 业务校验失败（非法文件类型、弱密码、重复用户名、块重叠 ≥ 块大小、提示词模板非法等） |
| 401 | 未认证 / token 无效或过期 / **角色已被变更或凭据已更新（需重新登录）** |
| 403 | 权限不足（如普通用户访问 admin 接口） |
| 404 | 资源不存在（会话、文档、用户、提示词 key、头像未设置） |
| 409 | 会话 id 已被他人占用（`POST /api/sessions`） |
| 422 | **请求结构校验失败**（FastAPI/Pydantic：缺少必填字段、类型不符、超出长度/范围、枚举值非法，如 `strategy` 非 `chapter/paragraph/fixed_token`） |
| 429 | 触发限流（20 次/分钟，`Retry-After` 头给出等待秒数） |
| 500 | 服务器内部错误（生产环境不泄露内部细节） |
| 502 | 上游 LLM 调用失败（摘要接口） |
| 503 | 未配置 LLM API Key（摘要接口；问答链路改为在 `answer` 内返回可读提示，不返回 503） |

## 5. WebSocket 协议

详见 [`docs/ws-protocol.md`](./ws-protocol.md)。帧类型：客户端 `auth/message/cancel/ping`，服务端 `auth_ok/token/done/cancelled/error/pong`。
