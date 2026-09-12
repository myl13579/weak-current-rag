"""创建管理员账号（引导用）。

注册接口只能创建普通用户（防自助提权），首个管理员通过本脚本创建。

用法（在 backend 目录下）：
    python scripts/create_admin.py --username admin --password "S0me-Str0ng-Pass"
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.user_service import user_service  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="创建管理员账号")
    parser.add_argument("--username", required=True, help="管理员用户名")
    parser.add_argument("--password", required=True, help="管理员密码（至少 8 位）")
    parser.add_argument("--nickname", default=None, help="显示昵称")
    args = parser.parse_args()

    try:
        user = user_service.create_user(
            args.username, args.password, role="admin", nickname=args.nickname
        )
    except ValueError as exc:
        print(f"创建失败: {exc}")
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"创建失败（请确认数据库已启动）: {type(exc).__name__}: {exc}")
        return 1

    print(f"已创建管理员: {user['username']} (id={user['id']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
