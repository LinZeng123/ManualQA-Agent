#!/usr/bin/env python3
"""
脚本说明：带图片输入的问答脚本，用视觉模型读取图片内容并结合用户问题生成回答。

代码流程：
- 输入图片路径、问题和模型配置。
- 把图片转为 base64 后调用视觉模型理解图片。
- 输出终端视觉问答结果。
- 用于图像内容确认，不直接改知识库。

说明：本文件已补充中文注释，重点解释数据流、关键规则和主入口；业务逻辑保持不变。
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import urllib.error
import urllib.request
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

# 全局配置：VL_PROMPT 是后续流程复用的常量。
VL_PROMPT = (
    "这是一张产品说明书中的插图。请按以下两行输出：\n"
    "第一行写：产品：<图中产品的名称，尽量具体，如 空调遥控器 / 电钻 / 相机>\n"
    "之后用简洁中文描述图片内容（关键部件、按钮、动作）。\n"
    "只输出对图片的客观描述，不要寒暄、不要编造图中没有的信息。\n"
    "用户的问题（作为描述时的侧重点参考）：{q}"
)

# 全局配置：MIME 是后续流程复用的常量。
MIME = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "bmp": "image/bmp", "gif": "image/gif"}


# 函数说明: 处理图片 ID、图片引用或图文绑定关系。
def describe_image(config: dict, api_key: str, image_path: Path, question: str) -> str:
    """说明：处理 describe_image 这一步的核心逻辑，供主流程或其他函数复用。"""
    data = image_path.read_bytes()
    b64 = base64.b64encode(data).decode("ascii")
    ext = image_path.suffix.lstrip(".").lower() or "png"
    mime = MIME.get(ext, "image/png")
    payload = {
        "model": compact(config.get("vl_model")) or "qwen-vl-max",
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                    {"type": "text", "text": VL_PROMPT.format(q=question or "（无特定问题，请整体描述）")},
                ],
            }
        ],
        "temperature": 0,
        "max_tokens": int(config.get("vl_max_tokens", 512)),
        "stream": False,
    }
    url = compact(config.get("base_url")).rstrip("/") + compact(config.get("endpoint") or "/chat/completions")
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    # 文件说明: 使用上下文管理器读写文件，确保资源及时关闭。
    with urllib.request.urlopen(request, timeout=int(config.get("timeout", 120))) as response:
        body = json.loads(response.read().decode("utf-8"))
    return compact(body["choices"][0]["message"]["content"])


# 函数说明: 脚本主入口，负责参数解析和串联完整处理流程。
def main() -> None:
    """说明：命令行入口，负责解析参数并串联完整处理流程。"""
    parser = argparse.ArgumentParser(description="Answer a question about an input image (multimodal branch).")
    parser.add_argument("--image", type=Path, required=True, help="Path to the input image.")
    parser.add_argument("--question", default="", help="Question about the image (optional).")
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--describe-only", action="store_true", help="Only run the vision description, skip manual retrieval.")
    args = parser.parse_args()

    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not args.image.exists():
        parser.error(f"image not found: {args.image}")
    config = load_json_config(args.config) if args.config else load_json_config()
    api_key = resolve_api_key(config)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not api_key:
        parser.error("Missing API key (set config.api_key or $DASHSCOPE_API_KEY).")
    config["api_key"] = api_key

    # 第一步：视觉模型识别并描述图片内容。
    description = describe_image(config, api_key, args.image, args.question)
    print("=== 图片识别/描述 (qwen-vl) ===")
    print(description)

    # 条件说明: 根据当前数据状态选择不同处理分支。
    if args.describe_only:
        return

    # 第二步：把图片描述落到手册知识库中，问题负责检索，图片描述负责补充上下文。
    # 第二步：用用户问题检索手册，图片描述只作为补充上下文，避免长图片描述淹没问题。
    retriever = UnifiedRetriever()
    engine = ChatEngine(retriever, answer_client=QwenAnswerClient(config))
    product = ""
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for line in description.splitlines():
        line = compact(line)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if line.startswith("产品") and ("：" in line or ":" in line):
            product = line.split("：", 1)[-1].split(":", 1)[-1].strip()
            break
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if args.question:
        query = f"{product} {args.question}".strip()
    else:
        query = description
    result = engine.answer(query, session_id="image-query")
    data = result.get("data") or {}
    print("\n=== 结合说明书的回答 ===")
    print(compact(data.get("answer")))
    image_ids = data.get("image_ids") or []
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if image_ids:
        print("\n相关插图ID:", ", ".join(image_ids))


# 主入口：直接运行本文件时从这里开始执行。
if __name__ == "__main__":
    main()
