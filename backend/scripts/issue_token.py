"""开发态 JWT 签发工具。

不通过 HTTP 暴露 token 端点（避免生产后门），仅在本地终端签发。

用法（在 backend 目录下）：
    python scripts/issue_token.py --role admin --sub dev-admin
    python scripts/issue_token.py --role user  --sub alice --minutes 60
"""
import argparse
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.middleware.auth import create_access_token  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="签发开发用 JWT")
    parser.add_argument("--sub", default="dev-user", help="用户标识（sub 声明）")
    parser.add_argument("--role", default="user", choices=["admin", "user"], help="角色声明")
    parser.add_argument(
        "--minutes", type=int, default=None, help="有效期（分钟），默认取 ACCESS_TOKEN_EXPIRE_MINUTES"
    )
    args = parser.parse_args()

    delta = timedelta(minutes=args.minutes) if args.minutes else None
    token = create_access_token({"sub": args.sub, "role": args.role}, delta)
    print(token)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
