# backend/scripts/evaluate_ragas.py
"""RAGAS 评估脚本（F23）。

对「检索 + 生成」质量做量化评估，指标：
- faithfulness      回答是否忠实于检索到的上下文（是否幻觉）
- answer_relevancy  回答与问题的相关性
- context_precision 检索上下文的精确度（无关片段越少越好）
- context_recall    检索上下文是否覆盖了回答所需的全部依据

前置条件（本脚本不自动安装，避免引入重依赖）：
    pip install ragas datasets

运行（需配置 LLM，本环境未联网时无法运行）：
    python scripts/evaluate_ragas.py --dataset examples/eval_dataset.jsonl

数据集为 JSONL，每行一个样本：
    {"question": "...", "ground_truth": "...", "answer": "...", "contexts": ["...", "..."]}
其中 answer / contexts 可由 `scripts/build_eval_dataset.py` 从知识库问答自动生成，
或手工标注 ground_truth（人工参考答案）。
"""
import argparse
import json
import sys
from pathlib import Path


def load_dataset(path: str) -> list[dict]:
    samples = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            samples.append(json.loads(line))
    return samples


def run_eval(samples: list[dict]) -> dict:
    try:
        from datasets import Dataset
        from ragas import evaluate
        from ragas.metrics import (
            answer_relevancy,
            context_precision,
            context_recall,
            faithfulness,
        )
    except ImportError as exc:
        print(
            "缺少 ragas / datasets 依赖。请先执行：\n"
            "    pip install ragas datasets\n"
            f"（原始错误：{exc}）"
        )
        sys.exit(1)

    dataset = Dataset.from_list(
        [
            {
                "question": s["question"],
                "ground_truth": s.get("ground_truth", ""),
                "answer": s.get("answer", ""),
                "contexts": s.get("contexts", []),
            }
            for s in samples
        ]
    )
    result = evaluate(
        dataset,
        metrics=[faithfulness, answer_relevancy, context_precision, context_recall],
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="RAGAS 评估")
    parser.add_argument("--dataset", default="examples/eval_dataset.jsonl")
    args = parser.parse_args()

    path = Path(args.dataset)
    if not path.exists():
        print(f"数据集不存在：{path}（请先准备 JSONL 评估样本）")
        return 1

    samples = load_dataset(str(path))
    if not samples:
        print("数据集为空")
        return 1

    print(f"加载 {len(samples)} 个评估样本")
    result = run_eval(samples)

    print("\n=== 评估结果 ===")
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
