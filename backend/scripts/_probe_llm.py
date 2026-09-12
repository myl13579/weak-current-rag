"""临时诊断：验证 get_chat_model 能否正常构造与调用。"""
import asyncio
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

print("=== 1) 构造 ChatModel ===")
try:
    from app.services.llm_factory import get_chat_model

    llm = get_chat_model(temperature=0.2)
    print("OK  构造成功:", type(llm).__name__)
except Exception:
    print("FAIL 构造失败")
    traceback.print_exc()
    raise SystemExit(1)

print("=== 2) 组装 LCEL 链 ===")
try:
    from langchain_core.output_parsers import StrOutputParser
    from langchain_core.prompts import ChatPromptTemplate

    chain = (
        ChatPromptTemplate.from_messages([("system", "你是助手"), ("user", "{q}")])
        | llm
        | StrOutputParser()
    )
    print("OK  链组装成功")
except Exception:
    print("FAIL 链组装失败")
    traceback.print_exc()
    raise SystemExit(1)

print("=== 3) 调用（预期网络不可达） ===")
try:
    result = asyncio.run(chain.ainvoke({"q": "你好"}))
    print("OK  调用成功:", str(result)[:60])
except Exception as exc:  # noqa: BLE001
    print(f"EXPECTED-FAIL 调用异常 -> {type(exc).__name__}: {str(exc)[:200]}")
