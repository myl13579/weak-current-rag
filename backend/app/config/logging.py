# backend/app/config/logging.py
"""日志安全（M5 修复）：抑制第三方库 DEBUG 日志 + 敏感信息脱敏 filter。

风险来源：httpx / openai / anthropic 等库在 DEBUG 级别会记录请求头，
其中含 Authorization / x-api-key 等密钥。若误开 DEBUG 日志，密钥会落盘。

防护双保险：
1. 强制这些库的日志级别 ≥ WARNING（其 INFO/DEBUG 才可能含 header）
2. 注册脱敏 filter，即使出现，也会把密钥值替换为 [REDACTED]
"""
import logging
import re

# 常见的敏感字段模式：Bearer token / x-api-key / api_key / password
_SENSITIVE_PATTERNS = [
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-=+/]+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"(x-api-key[\"'=:\s]+)[^\s,\"']+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"(api_key[\"'=:\s]+)[^\s,\"']+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"(password[\"'=:\s]+)[^\s,\"']+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"(authorization[\"'=:\s]+)[^\s,\"']+", re.IGNORECASE), r"\1[REDACTED]"),
]

# 需要抑制 DEBUG 的第三方库（它们会记录出站请求头）
_NOISY_LOGGERS = (
    "httpx",
    "httpcore",
    "openai",
    "anthropic",
    "urllib3",
    "requests",
)


class _RedactionFilter(logging.Filter):
    """把日志消息中的敏感值替换为 [REDACTED]。"""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001
            return True
        for pattern, repl in _SENSITIVE_PATTERNS:
            msg = pattern.sub(repl, msg)
        # 已格式化并脱敏，重置 args 避免二次格式化还原
        record.msg = msg
        record.args = ()
        return True


def install_logging_safety() -> None:
    """应用启动时调用一次：抑制噪声库 + 挂载脱敏 filter。"""
    for name in _NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    root = logging.getLogger()
    if not any(isinstance(f, _RedactionFilter) for f in root.filters):
        root.addFilter(_RedactionFilter())
