# WebSocket 协议定义（`/ws/chat`）

> 版本：v1.0　|　日期：2026-09-12　|　对应里程碑：M4
> 决策：**全量 WebSocket + wss 加密**（S1）

## 1. 端点

| 项 | 值 |
|----|----|
| 路径 | `/ws/chat` |
| 开发环境 | `ws://localhost:8000/ws/chat` |
| 生产环境 | `wss://<域名>/ws/chat`（TLS 由反向代理终止） |
| 认证方式 | 连接后**首帧 `auth`** 携带 JWT（不放 URL query，避免访问日志泄漏） |
| 鉴权凭据 | 不使用 Cookie，故不存在跨站 WebSocket 劫持（CSWSH） |

## 2. 帧格式（JSON）

### 2.1 客户端 → 服务端

| type | 字段 | 说明 |
|------|------|------|
| `auth` | `token` | **必须是首帧**，JWT 字符串 |
| `message` | `query`, `role?`, `session_id?` | 发起一轮问答；`role` 取值 user/engineer/designer/manager |
| `cancel` | — | 取消当前进行中的生成 |
| `ping` | `ts?` | 心跳，服务端回 `pong` 并回显 `ts` |

### 2.2 服务端 → 客户端

| type | 字段 | 说明 |
|------|------|------|
| `auth_ok` | `user`, `role` | 认证通过 |
| `token` | `data` | 流式增量文本 |
| `done` | `answer`, `references`, `intent`, `from_web`, `needs_clarification` | 一轮结束的完整结果（与 `/api/chat/ask` 的 `ChatAnswerResponse` 同构） |
| `cancelled` | — | 生成已被取消 |
| `pong` | `ts` | 心跳响应 |
| `error` | `message` | **致命**：本轮或本连接不可继续（认证失败、空闲超时、生成失败）。客户端应终止当前回合 |
| `warn` | `message` | **非致命**：单条帧被拒，连接与当前回答不受影响（空 query、未知帧类型、限流、上一轮未结束、非法 JSON 帧）。客户端只提示，**不得改写已流式输出的内容** |

> `error` / `warn` 的区分见代码审查 P2-9：原实现统一用 `error`，客户端只能一律
> 当致命错误处理，会把已输出的正文覆盖成错误文案。

## 3. 时序

```
客户端                                服务端
  │ ── 建立连接 ─────────────────────→ │
  │ ── {type:"auth", token} ─────────→ │
  │ ←──────── {type:"auth_ok", ...} ── │   (5s 内未认证 → 关闭 4401)
  │ ── {type:"message", query} ──────→ │
  │ ←──────── {type:"token", data} ─── │   (LangGraph 逐 token)
  │ ←──────── {type:"token", data} ─── │
  │ ←──────── {type:"done", ...} ───── │
  │ ── {type:"ping", ts} ────────────→ │
  │ ←──────── {type:"pong", ts} ────── │
```

## 4. 超时与关闭码

| 场景 | 行为 | 关闭码 |
|------|------|--------|
| 5s 内未发送 `auth` 首帧 / 首帧非法 | 回 `error` 后关闭 | `4401` |
| `auth` token 无效或过期 | 回 `error` 后关闭 | `4401` |
| 60s 无任何帧（空闲） | 回 `error` 后关闭 | `4408` |

## 5. 客户端重连策略

- 指数退避 + 抖动：`min(1000 * 2^n, 30000)ms + random(0~30%)`
- 重连成功后**重新发送认证帧**；离线期间产生的帧进入队列，连接就绪后按序冲刷
- 心跳：每 30s 发送一次 `ping`

## 6. wss 部署（Nginx 反代）

```nginx
server {
    listen 443 ssl;
    server_name example.com;
    ssl_certificate     /etc/nginx/certs/fullchain.pem;
    ssl_certificate_key /etc/nginx/certs/privkey.pem;

    location /ws/chat {
        proxy_pass http://backend:8000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_read_timeout 3600s;   # 长连接需放宽读超时
        proxy_send_timeout 3600s;
    }

    location /api/ { proxy_pass http://backend:8000; }
    location /     { proxy_pass http://frontend:80; }
}
```

> CSP 需放行 WebSocket：`connect-src 'self' ws: wss:`（已在 `app/main.py` 配置）。
> 前端按页面协议自动选择：HTTPS 页面 → `wss://`，HTTP 页面 → `ws://`（见 `frontend/src/ws/client.ts`）。

## 7. 验证

```bash
cd backend && python scripts/verify_ws.py
```

覆盖：非 auth 首帧、非法 token、合法 token 认证、ping/pong、空 query、无生成时 cancel、未知帧类型（7 项）。

> 真实流式（`message` → `token` → `done`）需 `DEEPSEEK_API_KEY` 与数据库，属端到端验证范围。

## 8. 已接入 / 待接入

已接入：
- 前端「停止生成」按钮：生成中发送按钮切换为「停止」，发送 `cancel` 帧
  （`useChatStream().cancel` → `ChatSocket.cancel`）。
- 登录态失效自动登出：服务端以 `4401` 关闭时，客户端停止重连并清理凭据回到登录页
  （见 `frontend/src/ws/client.ts` 与 `api/http.ts`）。

待接入：
- `session_id` 目前同时用作 checkpointer 的 `thread_id`（多轮记忆）与会话持久化主键；
  若后续需要「同一会话多端并发写入」的幂等去重，需另加幂等键。
