#!/usr/bin/env python3
"""RESTful /chat API — competition online-verification endpoint.

Spec:
  POST /chat   (Bearer Token auth)
  body : {"question": str(>=1, required), "images": [base64-dataurl x0-3], "session_id": str?, "stream": bool?}
  resp : {"code":0,"msg":"success","data":{"answer":str,"session_id":str,"timestamp":int}}

Routing by modality (reuses the same text pipeline as build_submission.py):
  - images present  -> qwen-vl-max "sees" the image(s), then qwen3.7-max answers from the manual.
  - text only       -> qwen3.7-max answers from the retrieved manual.
Multi-turn: session_id keeps short history so follow-ups ("刚才那个再详细点") have context.

Run:  python scripts/chat_server.py --serve --host 0.0.0.0 --port 8000
Auth: token = $KAFU_API_TOKEN  or  config.api_token  (printed on startup if defaulted).
Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import time
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, "scripts")
from chat_api import (
    ChatEngine,
    QwenAnswerClient,
    UnifiedRetriever,
    compact,
    load_json_config,
    resolve_api_key,
)

MAX_IMAGES = 3
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_HISTORY_TURNS = 3
DATAURL_RE = re.compile(r"^data:image/(png|jpe?g|webp|bmp|gif);base64,", re.I)

VL_PROMPT = (
    "这是用户在客服咨询中上传的图片。请按两行输出：\n"
    "第一行：产品：<图中产品或部件名称，尽量具体>\n"
    "之后简要客观描述图片内容（关键部件/状态/问题迹象）。不要编造图中没有的信息。\n"
    "用户的问题：{q}"
)

# in-memory session store: session_id -> list[(question, answer)]
_SESSIONS: dict[str, list[tuple[str, str]]] = {}


def vl_describe(config: dict, api_key: str, images: list[str], question: str) -> str:
    """Call qwen-vl on the uploaded base64 image(s); return a text description."""
    content: list[dict] = []
    for url in images:
        content.append({"type": "image_url", "image_url": {"url": url}})
    content.append({"type": "text", "text": VL_PROMPT.format(q=question or "（无文字，请描述图片）")})
    payload = {
        "model": compact(config.get("vl_model")) or "qwen-vl-max",
        "messages": [{"role": "user", "content": content}],
        "temperature": 0,
        "max_tokens": int(config.get("vl_max_tokens", 512)),
        "stream": False,
    }
    url = compact(config.get("base_url")).rstrip("/") + compact(config.get("endpoint") or "/chat/completions")
    req = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=int(config.get("timeout", 30))) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    return compact(body["choices"][0]["message"]["content"])


def validate_images(images: list) -> tuple[list[str], str]:
    """Return (clean_dataurls, error). Each must be a data:image/...;base64,... <=5MB; max 3."""
    if not isinstance(images, list):
        return [], "images must be a list"
    if len(images) > MAX_IMAGES:
        return [], f"at most {MAX_IMAGES} images allowed"
    out: list[str] = []
    for img in images:
        s = compact(img)
        if not DATAURL_RE.search(s):
            return [], "each image must be a data URL: data:image/{png|jpg|jpeg|webp};base64,...."
        b64 = s.split(",", 1)[1] if "," in s else ""
        try:
            raw = base64.b64decode(b64, validate=False)
        except Exception:
            return [], "invalid base64 image data"
        if len(raw) > MAX_IMAGE_BYTES:
            return [], "each image must be <= 5MB"
        out.append(s)
    return out, ""


def history_prefix(session_id: str) -> str:
    turns = _SESSIONS.get(session_id) or []
    if not turns:
        return ""
    recent = turns[-MAX_HISTORY_TURNS:]
    lines = [f"历史第{i+1}轮 - 用户：{q} 客服：{a[:200]}" for i, (q, a) in enumerate(recent)]
    return "【对话历史，供理解追问用】\n" + "\n".join(lines) + "\n\n【当前问题】\n"


def product_hint(description: str) -> str:
    for line in description.splitlines():
        line = compact(line)
        if line.startswith("产品") and ("：" in line or ":" in line):
            return line.split("：", 1)[-1].split(":", 1)[-1].strip()
    return ""


class ChatHandler(BaseHTTPRequestHandler):
    engine: ChatEngine
    config: dict
    api_key: str
    auth_token: str

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        if not self.auth_token:
            return False
        return compact(self.headers.get("Authorization")) == f"Bearer {self.auth_token}"

    def do_GET(self) -> None:
        if urlparse(self.path).path in {"/health", "/"}:
            self._json(200, {"code": 0, "msg": "success", "data": {"timestamp": int(time.time())}})
        else:
            self._json(404, {"code": 404, "msg": "not found"})

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/chat":
            self._json(404, {"code": 404, "msg": "not found"})
            return
        if not self._authorized():
            self._json(401, {"code": 401, "msg": "unauthorized: missing or invalid Bearer token"})
            return
        try:
            length = int(self.headers.get("Content-Length") or "0")
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except Exception as exc:
            self._json(400, {"code": 400, "msg": f"invalid JSON body: {exc}"})
            return

        question = compact(payload.get("question"))
        if not question and not payload.get("images"):
            self._json(400, {"code": 400, "msg": "question is required (length >= 1)"})
            return
        images, err = validate_images(payload.get("images") or [])
        if err:
            self._json(400, {"code": 400, "msg": err})
            return
        session_id = compact(payload.get("session_id")) or f"kf_{uuid.uuid4().hex[:16]}"

        try:
            prefix = history_prefix(session_id)
            if images:
                description = vl_describe(self.config, self.api_key, images, question)
                hint = product_hint(description)
                base_q = f"{hint} {question}".strip() if question else description
                query = f"{prefix}{base_q}\n【图片识别】{description}" if prefix else f"{base_q}\n【图片识别】{description}"
            else:
                query = f"{prefix}{question}" if prefix else question

            result = self.engine.answer(query, session_id=session_id)
            answer = compact((result.get("data") or {}).get("answer"))
            if not answer:
                answer = "您好，暂时未能为您找到确切信息，已为您转接人工客服，请稍候。"

            _SESSIONS.setdefault(session_id, []).append((question or "[图片]", answer))
            self._json(200, {
                "code": 0,
                "msg": "success",
                "data": {"answer": answer, "session_id": session_id, "timestamp": int(time.time())},
            })
        except Exception as exc:  # pragma: no cover - server safety
            self._json(500, {"code": 500, "msg": f"internal error: {exc}"})

    def log_message(self, fmt: str, *args) -> None:
        return


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="RESTful /chat API server (text + multimodal).")
    ap.add_argument("--serve", action="store_true")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--config", type=Path, default=None)
    args = ap.parse_args()

    config = load_json_config(args.config) if args.config else load_json_config()
    api_key = resolve_api_key(config)
    if not api_key:
        ap.error("Missing API key (config.api_key or $DASHSCOPE_API_KEY).")
    config["api_key"] = api_key
    auth_token = compact(os.environ.get("KAFU_API_TOKEN")) or compact(config.get("api_token"))
    if not auth_token:
        ap.error("Missing auth token. Set KAFU_API_TOKEN or config.api_token before starting the server.")

    retriever = UnifiedRetriever()
    engine = ChatEngine(retriever, answer_client=QwenAnswerClient(config))

    ChatHandler.engine = engine
    ChatHandler.config = config
    ChatHandler.api_key = api_key
    ChatHandler.auth_token = auth_token

    server = ThreadingHTTPServer((args.host, args.port), ChatHandler)
    print(f"[chat-server] POST http://{args.host}:{args.port}/chat", flush=True)
    print(f"[chat-server] auth: Bearer token required ({'*' * (len(auth_token) - 2)}{auth_token[-2:]})", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
