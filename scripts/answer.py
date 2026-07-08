#!/usr/bin/env python3
"""
脚本说明：简易命令行问答入口，根据问题描述调用检索或回答逻辑并输出结果。

代码流程：
- 输入命令行问题或描述文本。
- 调用本地回答能力获得简短答案。
- 输出终端 answer。
- 主要用于快速冒烟，不作为正式批量提交入口。

说明：本文件已补充中文注释，重点解释数据流、关键规则和主入口；业务逻辑保持不变。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, "scripts")
from chat_api import (
    ChatEngine,
    QwenAnswerClient,
    UnifiedRetriever,
    compact,
    load_json_config,
    resolve_api_key,
)
from answer_with_image import describe_image


# 函数说明: 处理产品名、手册归属或路由相关逻辑。
def product_from_description(description: str) -> str:
    """说明：根据题目或元数据判断产品名称和手册归属。"""
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for line in description.splitlines():
        line = compact(line)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if line.startswith("产品") and ("：" in line or ":" in line):
            return line.split("：", 1)[-1].split(":", 1)[-1].strip()
    return ""


# 函数说明: 脚本主入口，负责参数解析和串联完整处理流程。
def main() -> None:
    """说明：命令行入口，负责解析参数并串联完整处理流程。"""
    parser = argparse.ArgumentParser(description="Answer one question; auto-routes image vs text input.")
    parser.add_argument("--question", default="", help="The question text.")
    parser.add_argument("--image", type=Path, default=None, help="Optional input image -> multimodal branch.")
    parser.add_argument("--config", type=Path, default=None)
    args = parser.parse_args()
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not args.question and not args.image:
        parser.error("provide --question and/or --image")

    config = load_json_config(args.config) if args.config else load_json_config()
    api_key = resolve_api_key(config)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not api_key:
        parser.error("Missing API key (set config.api_key or $DASHSCOPE_API_KEY).")
    config["api_key"] = api_key

    retriever = UnifiedRetriever()
    engine = ChatEngine(retriever, answer_client=QwenAnswerClient(config))

    # 条件说明: 根据当前数据状态选择不同处理分支。
    if args.image:
        # --------------------------------------------------------------- 输入输出工具
        if not args.image.exists():
            parser.error(f"image not found: {args.image}")
        print(f"[route] 检测到图片输入 -> 多模态分支 (qwen-vl 识别 + qwen3.7-max 作答)")
        description = describe_image(config, api_key, args.image, args.question)
        print("\n=== 图片识别/描述 (qwen-vl) ===")
        print(description)
        product = product_from_description(description)
        query = f"{product} {args.question}".strip() if args.question else description
    else:
        # 纯文本分支：复用批量产品题的回答链路。
        print(f"[route] 纯文本输入 -> 文本分支 (qwen3.7-max)")
        query = args.question

    result = engine.answer(query, session_id="unified-answer")
    data = result.get("data") or {}
    print("\n=== 回答 (qwen3.7-max + 说明书检索) ===")
    print(compact(data.get("answer")))
    image_ids = data.get("image_ids") or []
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if image_ids:
        print("\n相关插图ID:", ", ".join(image_ids))


# 主入口：直接运行本文件时从这里开始执行。
if __name__ == "__main__":
    main()
