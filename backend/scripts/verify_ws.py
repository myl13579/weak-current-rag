"""M4 WebSocket 端点验证（认证 / 心跳 / 错误分支 / 取消）。

不依赖数据库与 LLM API Key；`message` 的真实流式分支需凭据，单独人工验证。

用法（在 backend 目录下）：
    python scripts/verify_ws.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.middleware.auth import create_access_token  # noqa: E402


def check(condition: bool, message: str) -> bool:
    print(f"{'PASS' if condition else 'FAIL'}  {message}")
    return condition


def main() -> int:
    ok = True
    client = TestClient(app)

    # 1) 首帧不是 auth
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "message", "query": "hi"})
        ok &= check(ws.receive_json().get("type") == "error", "非 auth 首帧 → error")

    # 2) 非法 token
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "auth", "token": "not-a-jwt"})
        ok &= check(ws.receive_json().get("type") == "error", "非法 token → error")

    # 3) 合法 token 全流程
    token = create_access_token({"sub": "tester", "role": "admin"})
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "auth", "token": token})
        ack = ws.receive_json()
        ok &= check(
            ack.get("type") == "auth_ok" and ack.get("role") == "admin",
            "合法 token → auth_ok（含角色）",
        )

        ws.send_json({"type": "ping", "ts": 1726128000})
        pong = ws.receive_json()
        ok &= check(
            pong.get("type") == "pong" and pong.get("ts") == 1726128000,
            "ping → pong 且 ts 回显",
        )

        # P2-9：非致命情形用 warn（连接与当前回答不受影响），
        # 致命情形（认证失败）才用 error
        ws.send_json({"type": "message", "query": "   "})
        ok &= check(ws.receive_json().get("type") == "warn", "空 query → warn（非致命）")

        ws.send_json({"type": "cancel"})
        ok &= check(
            ws.receive_json().get("type") == "warn",
            "无进行中生成时 cancel → warn（非致命）",
        )

        ws.send_json({"type": "unknown-frame"})
        ok &= check(ws.receive_json().get("type") == "warn", "未知帧类型 → warn（非致命）")

        # 连接仍可用：非致命帧不得影响后续通信
        ws.send_json({"type": "ping", "ts": 1})
        ok &= check(ws.receive_json().get("type") == "pong", "多次 warn 后连接仍可用")

    print("\n结果:", "全部通过" if ok else "存在失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
