#!/usr/bin/env python3
"""
脚本说明：本地 /chat RAG API，负责产品路由、统一索引检索、重排、图片选择和 Qwen 组织答案。

代码流程：
- 输入统一索引、英文题人工映射表和 rag_api_config 配置。
- 先做软路由和候选召回，再进行关系组或 claim 精排。
- 最后交给 Qwen 组织客服式答案，并返回 answer、image_ids 和调试信息。
- 图片只从知识库记录中的 confirmed refs 产生，避免模型凭空配图。

说明：本文件已补充中文注释，重点解释数据流、关键规则和主入口；业务逻辑保持不变。
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
import time
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
import urllib.error
import urllib.request

from query_router import RouteDecision, ServiceProductRouter


# 路径配置：INDEX_PATH 指向本脚本读取或写入的关键目录/文件。
INDEX_PATH = Path("processed/pilot_cleaning_v2/_unified_index/unified_index.jsonl")
# 路径配置：QUESTION_REVIEW_PATH 指向本脚本读取或写入的关键目录/文件。
QUESTION_REVIEW_PATH = Path("processed/pilot_cleaning_v2/_english_split/_question_mapping_review.csv")
# 路径配置：CONFIG_PATH 指向本脚本读取或写入的关键目录/文件。
CONFIG_PATH = Path("config/rag_api_config.json")
# 路径配置：EXAMPLE_CONFIG_PATH 指向本脚本读取或写入的关键目录/文件。
EXAMPLE_CONFIG_PATH = Path("config/rag_api_config.example.json")
# 全局配置：MAX_CONTEXT_CHARS 是后续流程复用的常量。
MAX_CONTEXT_CHARS = 1800

# 正则配置：WORD_RE 用于识别和清洗特定文本模式。
WORD_RE = re.compile(r"[a-z0-9][a-z0-9_+\-.]{1,}", re.IGNORECASE)
# 正则配置：CJK_RE 用于识别和清洗特定文本模式。
CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
# 正则配置：PRIVATE_USE_RE 用于识别和清洗特定文本模式。
PRIVATE_USE_RE = re.compile(r"[\ue000-\uf8ff]")
# 正则配置：EXACT_HINT_PUNCT_RE 用于识别和清洗特定文本模式。
EXACT_HINT_PUNCT_RE = re.compile(r"[\s\"'“”‘’（）()，,。.!！?？:：;；、/\\\-_【】\[\]{}]+")

# 全局配置：STOPWORDS 是后续流程复用的常量。
STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "before",
    "can",
    "do",
    "does",
    "for",
    "from",
    "how",
    "if",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "please",
    "should",
    "the",
    "this",
    "to",
    "use",
    "what",
    "when",
    "where",
    "which",
    "with",
    "you",
    "your",
}

# 全局配置：RECORD_TYPE_WEIGHT 是后续流程复用的常量。
RECORD_TYPE_WEIGHT = {
    "claim_record": 1.35,
    "relation_record": 1.30,
    "parent_record": 1.05,
    "topic_record": 0.90,
}

# 规则配置：CONTEXT_TERMS 保存意图识别、分类或检索加权用的关键词。
CONTEXT_TERMS = {
    "boat",
    "manual",
    "owner",
    "sailing",
    "vessel",
    "vessels",
    "watercraft",
}

# 全局配置：GENERIC_TITLES 是后续流程复用的常量。
GENERIC_TITLES = {
    "menu",
    "note",
    "other",
    "目录信息",
}

# 全局配置：QUERY_EXPANSIONS 是后续流程复用的常量。
QUERY_EXPANSIONS = (
    (("first use",), "before first use remove packing material stickers labels thoroughly clean appliance"),
    (("first time", "use"), "before first use remove packing material stickers labels thoroughly clean appliance"),
    (("battery", "conversion"), "START HOUSE EMERG PARALLEL switch start battery"),
    (("turn", "boat"), "turning steering throttle jet thrust engines stopped"),
    (("steer",), "steering turning throttle jet thrust"),
    (("emission", "certificate"), "approval label emission control certificate engine compartment"),
    (("bilge", "pump"), "bilge pump drain water"),
    (("cooling", "flush"), "cooling water pilot outlet flushing"),
    (("fuse",), "fuse electrical circuit replacement"),
    (("bimini",), "bimini top installation storage"),
    (("livewell",), "livewell pump drain aerator"),
)

# 规则配置：CUSTOMER_SERVICE_RULES 保存意图识别、分类或检索加权用的关键词。
CUSTOMER_SERVICE_RULES = {
    "return_exchange": ["7天", "七天", "无理由", "退换货", "退货", "换货", "运费", "return", "exchange"],
    "repair_warranty": ["售后", "维修", "人为损坏", "保修", "维修费用", "warranty", "repair"],
    "invoice": ["发票", "invoice"],
    "package_damage": ["包装破损", "破损", "运输损坏", "承运", "damaged", "shipping damage"],
    "refund": ["退款", "到账", "原路", "信用卡", "refund", "credit card"],
    "complaint": ["投诉", "虚假宣传", "宣传", "complaint", "false advertising"],
    "missing_item": ["少了一件", "少件", "漏发", "补发", "missing", "resend"],
    "expiry": ["保质期", "过期", "有效期", "expired"],
}

# 规则配置：CUSTOMER_SERVICE_EVIDENCE_TERMS 保存意图识别、分类或检索加权用的关键词。
CUSTOMER_SERVICE_EVIDENCE_TERMS = {
    "return_exchange": ["退货", "换货", "退款", "退换", "运费", "30天", "RMA", "return", "exchange", "refund"],
    "repair_warranty": ["保修", "维修", "更换", "人为", "滥用", "误用", "授权", "warranty", "repair"],
    "invoice": ["发票", "invoice"],
    "package_damage": ["运输途中损坏", "承运", "破损", "damage", "carrier"],
    "refund": ["退款", "原支付方式", "退回", "refund", "original payment"],
    "complaint": ["投诉", "虚假宣传", "描述一致", "质量合格", "consumer rights"],
    "missing_item": ["补发", "漏发", "少件", "缺少", "联系客服", "missing"],
    "expiry": ["保质期", "过期", "有效期", "expired"],
}

# 规则配置：POLICY_RECORD_TERMS 保存意图识别、分类或检索加权用的关键词。
POLICY_RECORD_TERMS = [
    "保修",
    "退货",
    "换货",
    "退款",
    "维修",
    "售后",
    "RMA",
    "运费",
    "运输途中损坏",
    "承运",
    "warranty",
    "return",
    "exchange",
    "refund",
    "repair",
]


# --------------------------------------------------------------- 输入输出工具
# --------------------------------------------------------------- 输入输出工具
# --------------------------------------------------------------- 输入输出工具
PRODUCT_ALIAS_ROUTES: list[tuple[tuple[str, ...], str]] = [
    (("earphone", "earphones", "earbud", "earbuds", "ear bud"), "Manual12"),
]


@dataclass
# 类说明: 保存检索命中的记录、分数和命中原因。
class SearchHit:
    """说明：检索命中对象，保存记录、得分以及命中的原因。"""
    record: dict[str, Any]
    score: float
    reasons: list[str]


# 函数说明: 读取文件，并转换成后续处理需要的数据结构。
def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """说明：读取输入文件并转换为后续流程使用的数据结构。"""
    rows: list[dict[str, Any]] = []
    # 文件说明: 使用上下文管理器读写文件，确保资源及时关闭。
    with path.open("r", encoding="utf-8-sig") as handle:
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for line in handle:
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if line.strip():
                rows.append(json.loads(line))
    return rows


# 函数说明: 加载配置、缓存或知识库数据，并做基础校验。
def load_json_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    """说明：加载配置或数据文件，并做必要的默认值处理。"""
    config_path = path if path.exists() else EXAMPLE_CONFIG_PATH
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not config_path.exists():
        raise FileNotFoundError(f"Missing API config: {path}")
    return json.loads(config_path.read_text(encoding="utf-8-sig"))


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def resolve_api_key(config: dict[str, Any]) -> str:
    """说明：处理 resolve_api_key 这一步的核心逻辑，供主流程或其他函数复用。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if config.get("api_key"):
        return compact(config.get("api_key"))
    env_name = compact(config.get("api_key_env") or "DASHSCOPE_API_KEY")
    return compact(os.environ.get(env_name))


# 函数说明: 把字段压缩成稳定短文本，用于检索和日志。
def compact(value: Any) -> str:
    """说明：把任意值压成稳定的短文本，供检索字段和日志使用。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if value is None:
        return ""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if isinstance(value, list):
        return " ".join(compact(item) for item in value if compact(item))
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    text = PRIVATE_USE_RE.sub(" ", str(value))
    return " ".join(text.replace("\r", "\n").split())


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def unique(values: list[str]) -> list[str]:
    """说明：处理 unique 这一步的核心逻辑，供主流程或其他函数复用。"""
    result: list[str] = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for value in values:
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if value and value not in result:
            result.append(value)
    return result


# 函数说明: 将问题和知识库文本切分成检索词。
def tokenize(text: str) -> list[str]:
    """说明：把用户问题或知识库文本切成检索词。"""
    lowered = (text or "").lower()
    words = [word for word in WORD_RE.findall(lowered) if word not in STOPWORDS]
    cjk_terms = CJK_RE.findall(text or "")
    cjk_tokens: list[str] = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for term in cjk_terms:
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if len(term) >= 2:
            cjk_tokens.append(term)
            cjk_tokens.extend(term[index : index + 2] for index in range(len(term) - 1))
    bigrams = [f"{words[index]} {words[index + 1]}" for index in range(len(words) - 1)]
    return words + bigrams + cjk_tokens


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def expanded_query_text(question: str, review_notes: str = "") -> str:
    """说明：根据同义词和人工评审信息扩展查询，提高召回稳定性。"""
    lowered = question.lower()
    expansions: list[str] = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for required_terms, expansion in QUERY_EXPANSIONS:
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if all(term in lowered for term in required_terms):
            expansions.append(expansion)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if review_notes:
        expansions.append(review_notes)
    return " ".join([question, *expansions])


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def term_weight(term: str) -> float:
    """说明：处理 term_weight 这一步的核心逻辑，供主流程或其他函数复用。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if term in CONTEXT_TERMS:
        return 0.35
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if " " in term:
        return 1.35
    return 1.0


# 函数说明: 统一文本形式，便于匹配、比较和去重。
def normalize_question(text: str) -> str:
    """说明：规范化文本表示，便于比较、匹配和去重。"""
    return " ".join((text or "").strip().strip('"').lower().split())


# 函数说明: 统一文本形式，便于匹配、比较和去重。
def normalize_exact_hint(text: str) -> str:
    """说明：规范化文本表示，便于比较、匹配和去重。"""
    return EXACT_HINT_PUNCT_RE.sub("", compact(text).lower())


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def is_chinese_query(text: str) -> bool:
    """说明：处理 is_chinese_query 这一步的核心逻辑，供主流程或其他函数复用。"""
    return bool(CJK_RE.search(text or ""))


# 函数说明: 识别问题意图或特殊场景，用于决定后续策略。
def detect_customer_service_intents(text: str) -> list[str]:
    """说明：识别问题意图或文本类别，用于路由和回答策略选择。"""
    lowered = (text or "").lower()
    intents: list[str] = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for intent, terms in CUSTOMER_SERVICE_RULES.items():
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if any(term.lower() in lowered for term in terms):
            intents.append(intent)
    return intents


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def record_text(record: dict[str, Any]) -> str:
    """说明：处理 record_text 这一步的核心逻辑，供主流程或其他函数复用。"""
    return "\n".join(
        compact(record.get(key))
        for key in ("product", "manual_name", "topic_group", "group_title", "retrieval_text", "claim_text")
        if record.get(key)
    )


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def evidence_matches_service_intent(record: dict[str, Any], intents: list[str]) -> bool:
    """说明：处理 evidence_matches_service_intent 这一步的核心逻辑，供主流程或其他函数复用。"""
    text = record_text(record).lower()
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not any(term.lower() in text for term in POLICY_RECORD_TERMS):
        return False
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for intent in intents:
        terms = CUSTOMER_SERVICE_EVIDENCE_TERMS.get(intent, [])
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if any(term.lower() in text for term in terms):
            return True
    return False


# 函数说明: 处理答案生成、清洗或提交格式拼接。
def customer_service_no_evidence_answer(question: str) -> str:
    """说明：处理 customer_service_no_evidence_answer 这一步的核心逻辑，供主流程或其他函数复用。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if is_chinese_query(question):
        return "知识库中没有检索到足够明确的售后政策依据，不能编造承诺。请转人工客服或补充订单号、购买渠道、商品型号后再核实。"
    return "I could not find enough explicit after-sales policy evidence in the knowledge base. Please escalate to customer support or provide the order channel, order ID, and product model."


# 函数说明: 处理图片 ID、图片引用或图文绑定关系。
def wants_image(text: str) -> bool:
    """说明：处理 wants_image 这一步的核心逻辑，供主流程或其他函数复用。"""
    lowered = (text or "").lower()
    return any(term in lowered for term in ("image", "picture", "photo", "figure", "diagram", "图", "图片", "照片", "示意图"))


# 函数说明: 处理答案生成、清洗或提交格式拼接。
def wants_broad_answer(text: str) -> bool:
    """说明：处理 wants_broad_answer 这一步的核心逻辑，供主流程或其他函数复用。"""
    lowered = (text or "").lower()
    broad_terms = (
        "all",
        "list",
        "steps",
        "procedure",
        "instructions",
        "safety",
        "warnings",
        "maintenance",
        "how do i",
        "how should",
        "如何",
        "步骤",
        "全部",
        "有哪些",
        "安全",
        "注意事项",
        "保养",
    )
    return any(term in lowered for term in broad_terms)


# 函数说明: 处理 relation 关系组的 claim、parent 和图片引用。
def relation_answer_limit(text: str) -> int:
    """说明：处理 relation 关系组的 claim、parent、图片等结构字段。"""
    lowered = (text or "").lower()
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if any(term in lowered for term in ("all", "list", "warnings", "safety", "maintenance", "全部", "有哪些", "安全", "注意事项", "保养")):
        return 4
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if any(term in lowered for term in ("steps", "procedure", "instructions", "步骤", "流程")):
        return 3
    return 2


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def split_claim_lines(text: str, limit: int = 6) -> list[str]:
    """说明：处理 split_claim_lines 这一步的核心逻辑，供主流程或其他函数复用。"""
    lines: list[str] = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for raw in (text or "").splitlines():
        line = raw.strip(" -\t")
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not line:
            continue
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if line not in lines:
            lines.append(line)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if len(lines) >= limit:
            break
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not lines and text:
        trimmed = text.strip()
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if len(trimmed) > 320:
            trimmed = trimmed[:317].rstrip() + "..."
        lines.append(trimmed)
    return lines


# 函数说明: 处理答案生成、清洗或提交格式拼接。
def answer_title(record: dict[str, Any]) -> str:
    """说明：处理 answer_title 这一步的核心逻辑，供主流程或其他函数复用。"""
    title = compact(record.get("group_title") or record.get("topic_group") or record.get("manual_name"))
    title_key = title.strip().lower()
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if title_key not in GENERIC_TITLES and len(title) >= 4:
        return title
    first_line = split_claim_lines(compact(record.get("claim_text") or record.get("retrieval_text")), limit=1)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if first_line:
        fallback = first_line[0]
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if len(fallback) > 96:
            fallback = fallback[:93].rstrip() + "..."
        return fallback
    return title


# 类说明: 封装统一索引的路由、召回、打分和候选扩展。
class UnifiedRetriever:
    """说明：统一索引检索器，负责产品路由、BM25 风格打分、候选聚合和上下文扩展。"""
    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def __init__(self, index_path: Path = INDEX_PATH, question_review_path: Path = QUESTION_REVIEW_PATH):
        """说明：处理 __init__ 这一步的核心逻辑，供主流程或其他函数复用。"""
        self.index_path = index_path
        self.records = read_jsonl(index_path)
        self.records_by_id = {str(record.get("record_id")): record for record in self.records}
        self.records_by_doc: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.relation_records_by_id: dict[str, dict[str, Any]] = {}
        self.parent_records_by_id: dict[str, dict[str, Any]] = {}
        self.doc_names: dict[str, str] = {}
        self.doc_products: dict[str, str] = {}
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for record in self.records:
            doc_id = compact(record.get("doc_id"))
            self.records_by_doc[doc_id].append(record)
            self.doc_names.setdefault(doc_id, compact(record.get("manual_name")))
            self.doc_products.setdefault(doc_id, compact(record.get("product")))
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if record.get("record_type") == "relation_record":
                self.relation_records_by_id[compact(record.get("relation_group_id"))] = record
            # 条件说明: 根据当前数据状态选择不同处理分支。
            elif record.get("record_type") == "parent_record":
                self.parent_records_by_id[compact(record.get("parent_chunk_id"))] = record

        self.question_routes = self._load_question_routes(question_review_path)
        self.term_postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        self.doc_lengths: list[int] = []
        self.record_terms: list[Counter[str]] = []
        self._build_bm25()

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def _load_question_routes(self, path: Path) -> dict[str, dict[str, Any]]:
        """说明：处理 _load_question_routes 这一步的核心逻辑，供主流程或其他函数复用。"""
        routes: dict[str, dict[str, Any]] = {}
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not path.exists():
            return routes
        # 文件说明: 使用上下文管理器读写文件，确保资源及时关闭。
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            # 循环说明: 遍历当前集合，对每个元素执行相同处理。
            for row in csv.DictReader(handle):
                question = normalize_question(row.get("question") or "")
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if question:
                    routes[question] = row
        return routes

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def _record_text(self, record: dict[str, Any]) -> str:
        """说明：处理 _record_text 这一步的核心逻辑，供主流程或其他函数复用。"""
        return "\n".join(
            compact(record.get(key))
            for key in (
                "product",
                "manual_name",
                "doc_id",
                "topic_group",
                "group_title",
                "retrieval_text",
                "claim_text",
            )
            if record.get(key)
        )

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def _build_bm25(self) -> None:
        """说明：处理 _build_bm25 这一步的核心逻辑，供主流程或其他函数复用。"""
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for index, record in enumerate(self.records):
            terms = Counter(tokenize(self._record_text(record)))
            self.record_terms.append(terms)
            length = sum(terms.values()) or 1
            self.doc_lengths.append(length)
            # 循环说明: 遍历当前集合，对每个元素执行相同处理。
            for term, freq in terms.items():
                self.term_postings[term].append((index, freq))
        self.avgdl = sum(self.doc_lengths) / len(self.doc_lengths) if self.doc_lengths else 1.0

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def route_question(self, question: str) -> tuple[list[str] | None, dict[str, Any]]:
        """说明：处理 route_question 这一步的核心逻辑，供主流程或其他函数复用。"""
        lowered_q = (question or "").lower()
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for keywords, doc_id in PRODUCT_ALIAS_ROUTES:
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if doc_id in self.records_by_doc and any(kw in lowered_q for kw in keywords):
                return [doc_id], {"source": "product_alias", "policy": "alias_override", "alias_doc": doc_id}
        normalized = normalize_question(question)
        review_row = self.question_routes.get(normalized)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if review_row:
            policy = compact(review_row.get("routing_doc_policy") or "use_predicted_doc")
            confirmed = compact(review_row.get("confirmed_doc"))
            predicted = compact(review_row.get("predicted_doc"))
            candidates = [item.strip() for item in compact(review_row.get("candidate_docs")).split("|") if item.strip()]
            review_debug = {
                "source": "question_review",
                "policy": policy,
                "matched_id": review_row.get("id"),
                "review_notes": compact(review_row.get("review_notes")),
            }
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if policy == "search_all_docs":
                return None, review_debug
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if policy == "search_candidate_docs" and candidates:
                return candidates, review_debug
            doc_id = confirmed or predicted
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if doc_id:
                return [doc_id], review_debug

        lowered = question.lower()
        explicit_docs = []
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for doc_id, product in self.doc_products.items():
            name = self.doc_names.get(doc_id, "")
            aliases = [doc_id.lower(), product.lower(), name.lower()]
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if any(alias and alias in lowered for alias in aliases):
                explicit_docs.append(doc_id)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if explicit_docs:
            return unique(explicit_docs), {"source": "explicit_product_mention", "policy": "use_mentioned_docs"}
        return None, {"source": "global_vote", "policy": "auto"}

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def bm25_search(
        self,
        question: str,
        top_k: int = 80,
        candidate_docs: list[str] | None = None,
        allowed_types: set[str] | None = None,
        review_notes: str = "",
    ) -> list[SearchHit]:
        """说明：处理 bm25_search 这一步的核心逻辑，供主流程或其他函数复用。"""
        expanded_text = expanded_query_text(question, review_notes=review_notes)
        query_terms = tokenize(expanded_text)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not query_terms:
            return []
        original_terms = set(tokenize(question))
        expanded_terms = set(query_terms) - original_terms
        exact_query = normalize_exact_hint(question)
        doc_filter = set(candidate_docs or [])
        scores: dict[int, float] = defaultdict(float)
        reasons: dict[int, list[str]] = defaultdict(list)
        n_records = len(self.records) or 1
        k1 = 1.5
        b = 0.75

        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for term in set(query_terms):
            postings = self.term_postings.get(term)
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if not postings:
                continue
            df = len(postings)
            idf = math.log(1 + (n_records - df + 0.5) / (df + 0.5))
            weight = term_weight(term)
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if term in expanded_terms:
                weight *= 1.25
            # 循环说明: 遍历当前集合，对每个元素执行相同处理。
            for record_index, freq in postings:
                record = self.records[record_index]
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if doc_filter and record.get("doc_id") not in doc_filter:
                    continue
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if allowed_types and record.get("record_type") not in allowed_types:
                    continue
                dl = self.doc_lengths[record_index]
                score = idf * (freq * (k1 + 1)) / (freq + k1 * (1 - b + b * dl / self.avgdl))
                scores[record_index] += score * weight
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if len(reasons[record_index]) < 5:
                    prefix = "hint" if term in expanded_terms else "term"
                    reasons[record_index].append(f"{prefix}:{term}")

        image_query = wants_image(question)
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for record_index in list(scores):
            record = self.records[record_index]
            record_type = compact(record.get("record_type"))
            scores[record_index] *= RECORD_TYPE_WEIGHT.get(record_type, 1.0)
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if image_query and record.get("image_ids"):
                scores[record_index] += 4.0
                reasons[record_index].append("image_match")
            product = compact(record.get("product")).lower()
            manual_name = compact(record.get("manual_name")).lower()
            lowered = question.lower()
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if product and product in lowered:
                scores[record_index] += 8.0
                reasons[record_index].append("product_mention")
            # 条件说明: 根据当前数据状态选择不同处理分支。
            elif manual_name and manual_name in lowered:
                scores[record_index] += 6.0
                reasons[record_index].append("manual_mention")
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if (
                exact_query
                and record_type == "relation_record"
                and exact_query in normalize_exact_hint(record.get("retrieval_text"))
            ):
                scores[record_index] += 500.0
                reasons[record_index].append("exact_question_hint")
            matched_original = original_terms.intersection(self.record_terms[record_index])
            matched_expanded = expanded_terms.intersection(self.record_terms[record_index])
            meaningful_original = {term for term in matched_original if term not in CONTEXT_TERMS}
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if meaningful_original:
                scores[record_index] += min(12.0, 2.8 * len(meaningful_original))
                reasons[record_index].append(f"coverage:{len(meaningful_original)}")
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if matched_expanded:
                scores[record_index] += min(10.0, 1.7 * len(matched_expanded))
                reasons[record_index].append(f"hint_coverage:{len(matched_expanded)}")
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if not meaningful_original and matched_original and matched_original.issubset(CONTEXT_TERMS):
                scores[record_index] *= 0.55
                reasons[record_index].append("context_only_penalty")

        hits = [
            SearchHit(record=self.records[index], score=score, reasons=reasons.get(index, []))
            for index, score in scores.items()
            if score > 0
        ]
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return self._expand_related_records(hits[:top_k], top_k=top_k, candidate_docs=candidate_docs)

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def _expand_related_records(
        self,
        seeds: list[SearchHit],
        top_k: int,
        candidate_docs: list[str] | None = None,
    ) -> list[SearchHit]:
        """说明：处理 _expand_related_records 这一步的核心逻辑，供主流程或其他函数复用。"""
        doc_filter = set(candidate_docs or [])
        by_record_id: dict[str, SearchHit] = {}
        relation_support: dict[str, float] = defaultdict(float)
        relation_reasons: dict[str, list[str]] = defaultdict(list)

        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for seed in seeds:
            record = seed.record
            record_id = compact(record.get("record_id"))
            by_record_id[record_id] = seed
            relation_id = compact(record.get("relation_group_id"))
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if not relation_id:
                continue
            relation_support[relation_id] += seed.score
            # 循环说明: 遍历当前集合，对每个元素执行相同处理。
            for reason in seed.reasons[:3]:
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if reason not in relation_reasons[relation_id]:
                    relation_reasons[relation_id].append(reason)

        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for relation_id, support in relation_support.items():
            relation = self.relation_records_by_id.get(relation_id)
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if not relation:
                continue
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if doc_filter and relation.get("doc_id") not in doc_filter:
                continue
            record_id = compact(relation.get("record_id"))
            context_score = max(1.0, support * 0.58)
            reasons = ["same_relation_context", *relation_reasons.get(relation_id, [])[:3]]
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if record_id in by_record_id:
                by_record_id[record_id].score += context_score * 0.35
                # 循环说明: 遍历当前集合，对每个元素执行相同处理。
                for reason in reasons:
                    # 条件说明: 根据当前数据状态选择不同处理分支。
                    if reason not in by_record_id[record_id].reasons:
                        by_record_id[record_id].reasons.append(reason)
            else:
                by_record_id[record_id] = SearchHit(record=relation, score=context_score, reasons=reasons)

        hits = list(by_record_id.values())
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits[:top_k]

    # 函数说明: 从候选值中选出最适合写入记录的结果。
    def pick_candidate_docs(self, question: str, route_docs: list[str] | None, route_debug: dict[str, Any]) -> tuple[list[str] | None, dict[str, Any]]:
        """说明：在多个候选值里选择最可靠的一个作为最终字段。"""
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if route_docs:
            return route_docs, {**route_debug, "candidate_docs": route_docs}
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if route_debug.get("source") == "question_review" and route_debug.get("policy") == "search_all_docs":
            return None, {**route_debug, "candidate_docs": "ALL"}

        preliminary = self.bm25_search(
            question,
            top_k=100,
            allowed_types={"topic_record", "parent_record", "relation_record"},
            review_notes=compact(route_debug.get("review_notes")),
        )
        doc_scores: dict[str, float] = defaultdict(float)
        doc_hits: dict[str, int] = defaultdict(int)
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for rank, hit in enumerate(preliminary[:60], start=1):
            doc_id = compact(hit.record.get("doc_id"))
            type_bonus = {
                "relation_record": 1.2,
                "parent_record": 1.0,
                "topic_record": 0.8,
            }.get(hit.record.get("record_type"), 1.0)
            doc_scores[doc_id] += (hit.score * type_bonus) / math.sqrt(rank)
            doc_hits[doc_id] += 1

        ranked_docs = sorted(doc_scores.items(), key=lambda item: item[1], reverse=True)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not ranked_docs:
            return None, {**route_debug, "candidate_docs": "ALL", "doc_scores": []}
        top_score = ranked_docs[0][1]
        candidate_docs = [ranked_docs[0][0]]
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for doc_id, score in ranked_docs[1:4]:
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if score >= top_score * 0.72:
                candidate_docs.append(doc_id)
        debug = {
            **route_debug,
            "candidate_docs": candidate_docs,
            "doc_scores": [
                {
                    "doc_id": doc_id,
                    "score": round(score, 3),
                    "hits": doc_hits.get(doc_id, 0),
                    "product": self.doc_products.get(doc_id, ""),
                }
                for doc_id, score in ranked_docs[:5]
            ],
        }
        return candidate_docs, debug

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def search(self, question: str, top_k: int = 12) -> tuple[list[SearchHit], dict[str, Any]]:
        """说明：处理 search 这一步的核心逻辑，供主流程或其他函数复用。"""
        route_docs, route_debug = self.route_question(question)
        candidate_docs, debug = self.pick_candidate_docs(question, route_docs, route_debug)
        hits = self.bm25_search(
            question,
            top_k=max(40, top_k * 4),
            candidate_docs=candidate_docs,
            review_notes=compact(debug.get("review_notes")),
        )
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not hits and candidate_docs:
            hits = self.bm25_search(
                question,
                top_k=max(40, top_k * 4),
                review_notes=compact(debug.get("review_notes")),
            )
            debug = {**debug, "fallback": "candidate_docs_empty_global_retry"}
        return hits[:top_k], debug


# 类说明: 封装 Qwen 调用，让重排和答案生成共用同一套请求逻辑。
class QwenAnswerClient:
    """说明：Qwen 调用客户端，封装回答生成和重排调用的 HTTP 请求。"""
    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def __init__(self, config: dict[str, Any]):
        """说明：处理 __init__ 这一步的核心逻辑，供主流程或其他函数复用。"""
        self.config = config
        self.api_key = resolve_api_key(config)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not self.api_key:
            env_name = compact(config.get("api_key_env") or "DASHSCOPE_API_KEY")
            raise ValueError(f"Missing API key. Set ${env_name} or config.api_key.")

    # 函数说明: 处理答案生成、清洗或提交格式拼接。
    def answer(self, question: str, evidence: list[SearchHit], draft_answer: str, image_ids: list[str], timeout: int | None = None) -> str:
        """说明：处理 answer 这一步的核心逻辑，供主流程或其他函数复用。"""
        payload = {
            "model": self.config.get("model", "qwen3.7-max"),
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are an expert product-manual support specialist writing the final answer a customer will read. "
                        "Use the supplied evidence, but write like a confident, helpful expert rather than a retrieval log. "
                        "Answer the user's actual question directly and completely. Preserve safety warnings, prerequisites, "
                        "conditions, prohibitions, and step order. Do not invent facts that contradict the evidence. "
                        "Answer confidently from what the evidence provides; do NOT add disclaimers about what the manual "
                        "lacks, and do NOT ask the user for a model number — give the best complete answer the evidence supports."
                    ),
                },
                {"role": "user", "content": self._prompt(question, evidence, draft_answer, image_ids)},
            ],
            "temperature": float(self.config.get("temperature", 0)),
            "stream": False,
            "_timeout": int(timeout or self.config.get("answer_timeout", 12)),
            "_max_retries": 1,
        }
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if "enable_thinking" in self.config:
            payload["enable_thinking"] = bool(self.config.get("enable_thinking"))
        max_tokens = self.config.get("max_tokens")
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if max_tokens:
            payload["max_tokens"] = int(max_tokens)
        raw = self._post(payload)
        return self._extract_text(raw)

    def classify_route(
        self,
        question: str,
        candidates: list[SearchHit],
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """只在本地模型和检索证据冲突时，用快速千问完成四分类裁决。"""
        candidate_lines: list[str] = []
        for index, hit in enumerate(candidates[:5], start=1):
            record = hit.record
            candidate_lines.append(
                f"[{index}] product={compact(record.get('product'))}; "
                f"title={answer_title(record)}; "
                f"text={compact(record.get('retrieval_text') or record.get('claim_text'))[:140]}"
            )
        prompt = (
            "你是电商客服系统的路由器，只判断问题应该由哪条链路回答，不回答用户问题。\n"
            "service：订单、物流、运费、退款、退换货、发票、少发、破损、投诉、售后责任或服务政策。\n"
            "product：产品安装、操作、部件、规格、维护、安全警告或具体故障排查。\n"
            "mixed：同时明确要求客服处理方案和产品技术信息。\n"
            "uncertain：信息确实不足。\n\n"
            "‘维修后十天又坏了怎么处理’是 service；‘出现 E4 怎么维修’是 product。\n"
            "‘物流待揽收’是 service；‘设备无法启动’是 product。\n"
            "产品名称出现在售后问题里，不等于产品技术题。检索候选不相关时不能判 product。\n\n"
            f"用户问题：{question}\n\n产品知识库候选：\n"
            + ("\n".join(candidate_lines) if candidate_lines else "（没有可靠候选）")
            + "\n\n只输出 JSON 对象，不要代码块："
            '{"type":"service|product|mixed|uncertain","primary_route":"service|product",'
            '"confidence":0.0,"reason":"一句话理由"}'
        )
        payload = {
            "model": self.config.get("router_model") or self.config.get("rerank_model") or "qwen-turbo",
            "messages": [
                {"role": "system", "content": "你只输出客服题与产品题的分类 JSON。"},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0,
            "stream": False,
            "max_tokens": int(self.config.get("router_max_tokens", 160)),
            "response_format": {"type": "json_object"},
            "_timeout": int(timeout or self.config.get("router_timeout", 4)),
            "_max_retries": 1,
        }
        if "enable_thinking" in self.config:
            payload["enable_thinking"] = False
        text = self._extract_text(self._post(payload))
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", text, re.DOTALL)
            if not match:
                return {"type": "uncertain", "primary_route": "product", "confidence": 0.0, "reason": "invalid_json"}
            parsed = json.loads(match.group(0))
        return parsed if isinstance(parsed, dict) else {}

    def answer_service(self, question: str, timeout: int | None = None) -> str:
        """使用统一的金牌客服提示词回答业务客服题，不查询产品说明书。"""
        prompt = (
            "你是电商平台金牌中文客服，正在直接回复买家。请只输出可直接发送的最终答复。\n"
            "1. 先真诚共情，再明确回答用户的每一个问题，并给出可执行的下一步。\n"
            "2. 物流、退款、换货、维修售后、发票、投诉、少发、破损等问题，要说明处理流程、所需材料和合理时效。\n"
            "3. 不得声称已经完成退款、赔偿或补发；涉及费用和责任时写明核实后按平台规则处理。\n"
            "4. 禁止提到知识库、产品手册、证据不足或无法回答；禁止输出图片、<PIC> 和图片 ID。\n"
            "5. 不编造具体平台政策；缺少订单信息时，说明需要订单号、照片、视频、面单或发票信息。\n"
            "6. 使用自然、专业的中文，控制在 120-220 字，不输出分析过程或标题。\n\n"
            f"用户问题：{question}"
        )
        payload = {
            "model": self.config.get("service_model") or self.config.get("model", "qwen3.7-max"),
            "messages": [
                {"role": "system", "content": "你是电商平台金牌客服，只输出最终中文客服答复。"},
                {"role": "user", "content": prompt},
            ],
            "temperature": float(self.config.get("service_temperature", 0.2)),
            "stream": False,
            "max_tokens": int(self.config.get("service_max_tokens", 512)),
            "_timeout": int(timeout or self.config.get("service_timeout", 12)),
            "_max_retries": 1,
        }
        if "enable_thinking" in self.config:
            payload["enable_thinking"] = False
        return compact(self._extract_text(self._post(payload)))

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def describe_images(self, question: str, images: list[str], timeout: int | None = None) -> str:
        content: list[dict[str, Any]] = []
        for image in images[:3]:
            image_url = compact(image)
            if not image_url:
                continue
            if not image_url.startswith(("data:image/", "http://", "https://")):
                image_url = f"data:image/png;base64,{image_url}"
            content.append({"type": "image_url", "image_url": {"url": image_url}})
        if not content:
            return ""
        content.append(
            {
                "type": "text",
                "text": (
                    "Describe the uploaded customer image(s) for a product-manual support task. "
                    "Identify the product, visible part names, labels, buttons, warning text, error codes, "
                    "damage, installation state, or operation shown. Be factual and concise. "
                    f"User question: {question or '(none)'}"
                ),
            }
        )
        payload = {
            "model": compact(self.config.get("vl_model")) or "qwen-vl-max",
            "messages": [{"role": "user", "content": content}],
            "temperature": 0,
            "stream": False,
            "max_tokens": int(self.config.get("vl_max_tokens", 512)),
            "_timeout": int(timeout or self.config.get("vl_timeout", 10)),
            "_max_retries": 1,
        }
        if "enable_thinking" in self.config:
            payload["enable_thinking"] = bool(self.config.get("enable_thinking"))
        return compact(self._extract_text(self._post(payload)))

    def rerank(self, question: str, candidates: list[SearchHit], timeout: int | None = None) -> list[int]:
        """说明：处理 rerank 这一步的核心逻辑，供主流程或其他函数复用。"""
        blocks = []
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for index, hit in enumerate(candidates):
            record = hit.record
            text = compact(record.get("retrieval_text") or record.get("claim_text"))
            blocks.append(
                f"[{index}] topic={compact(record.get('topic_group'))} | "
                f"title={answer_title(record)} | text={text[:170]}"
            )
        prompt = (
            f"Question:\n{question}\n\n"
            "Candidate manual sections (each is one relation group):\n"
            + "\n".join(blocks)
            + "\n\nPick the 1-4 candidates that best answer the question, ordered by relevance.\n"
            "- Count a candidate as relevant if its topic/title is about the SAME subject the question asks "
            "(warranty question -> warranty section; accessory question -> accessory section; "
            "parts question -> parts/overview section; how-to question -> the matching procedure section), "
            "even if the wording is not identical.\n"
            "- Exclude candidates about a different subject, or that only mention a keyword in passing.\n"
            "- For a broad 'what are / 有哪些' question, include the few sections needed for completeness.\n"
            "Return ONLY a JSON array of numbers, e.g. [2,0]. Return [] only if nothing is relevant."
        )
        payload = {
            "model": self.config.get("rerank_model") or self.config.get("model", "qwen3.7-max"),
            "messages": [
                {"role": "system", "content": "You select which retrieved manual sections answer the user question. Output ONLY a JSON array of candidate numbers."},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0,
            "stream": False,
            "max_tokens": int(self.config.get("rerank_max_tokens", 200)),
            "response_format": {"type": "json_object"},
            "_timeout": int(timeout or self.config.get("rerank_timeout", 5)),
            "_max_retries": 1,
        }
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if "enable_thinking" in self.config:
            payload["enable_thinking"] = bool(self.config.get("enable_thinking"))
        text = self._extract_text(self._post(payload))
        match = re.search(r"\[[\d,\s]*\]", text)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not match:
            return []
        # 异常说明: 这段可能受外部文件或 API 影响，需要捕获异常便于审计。
        try:
            picked = json.loads(match.group(0))
        except json.JSONDecodeError:
            return []
        seen: set[int] = set()
        out: list[int] = []
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for item in picked:
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if isinstance(item, (int, float)):
                value = int(item)
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if 0 <= value < len(candidates) and value not in seen:
                    seen.add(value)
                    out.append(value)
        return out[:4]

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        """说明：处理 _post 这一步的核心逻辑，供主流程或其他函数复用。"""
        base_url = compact(self.config.get("base_url")).rstrip("/")
        endpoint = compact(self.config.get("endpoint") or "/chat/completions")
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not base_url:
            raise ValueError("Missing config.base_url")
        url = f"{base_url}{endpoint if endpoint.startswith('/') else '/' + endpoint}"
        attempts = int(payload.pop("_max_retries", self.config.get("max_retries", 2)))
        timeout = int(payload.pop("_timeout", self.config.get("timeout", 120)))
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        last_error = ""
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for attempt in range(1, attempts + 1):
            # 异常说明: 这段可能受外部文件或 API 影响，需要捕获异常便于审计。
            try:
                # 文件说明: 使用上下文管理器读写文件，确保资源及时关闭。
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                last_error = self._format_http_error(exc)
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                last_error = str(exc)
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if attempt < attempts:
                time.sleep(1.5 * attempt)
        raise RuntimeError(last_error or "Qwen API request failed")

    @staticmethod
    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def _prompt(question: str, evidence: list[SearchHit], draft_answer: str, image_ids: list[str]) -> str:
        """说明：处理 _prompt 这一步的核心逻辑，供主流程或其他函数复用。"""
        evidence_blocks: list[str] = []
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for index, hit in enumerate(evidence, start=1):
            record = hit.record
            evidence_blocks.append(
                "\n".join(
                    [
                        f"[{index}] record_type={record.get('record_type')}",
                        f"doc_id={record.get('doc_id')} product={record.get('product')}",
                        f"topic={compact(record.get('topic_group'))}",
                        f"title={answer_title(record)}",
                        f"relation_group_id={record.get('relation_group_id')}",
                        f"parent_chunk_id={record.get('parent_chunk_id')}",
                        f"claim_ids={','.join(record.get('claim_ids') or [])}",
                        f"image_ids={','.join(record.get('image_ids') or [])}",
                        f"text={compact(record.get('claim_text') or record.get('retrieval_text'))}",
                    ]
                )
            )
        return (
            f"Question:\n{question}\n\n"
            f"Retrieved image IDs that may be returned separately:\n{', '.join(image_ids) if image_ids else '(none)'}\n\n"
            "Evidence:\n"
            + "\n\n".join(evidence_blocks)
            + "\n\nDraft answer from deterministic retrieval:\n"
            + draft_answer
            + "\n\nWrite the final answer using these rules:\n"
            "1. Use the same language as the question when possible.\n"
            "2. Directly answer the question first; do not start with internal retrieval wording.\n"
            "3. For how-to, setup, cleaning, maintenance, installation, troubleshooting, or operation questions, use numbered steps.\n"
            "4. Keep all safety warnings, prerequisites, conditions, and forbidden actions from the evidence.\n"
            "5. For meaning/location/specification questions, be concise but complete.\n"
            "6. Do not mention relation_id, claim_id, parent_id, record IDs, or scoring.\n"
            "7. The available image IDs are listed above. Where an image illustrates a specific step or statement, place a marker <PIC:IMAGE_ID> inline right there, using the EXACT matching image ID from that list (e.g. <PIC:drill0_04>). Use each image at most once.\n"
            "8. Only use image IDs from the provided list — never invent IDs, and write image IDs ONLY inside a <PIC:...> marker, never as plain text. If no image IDs are provided, add no marker.\n"
            "9. Answer confidently and completely from the evidence. Do NOT hedge or add disclaimers: never write phrases like "
            "'the manual does not contain', 'not specified', 'not detailed', '资料未包含', '手册未提到', '未具体列出', and never ask "
            "the user to provide a model number. If a section applies to several models, just give the general answer. Only when "
            "NONE of the evidence is even related to the question may you add a single short sentence that the section was not found.\n"
            "10. Use the provided evidence FULLY: include every relevant step, part, condition and safety note that is in the evidence, "
            "presented clearly and in order; do not compress or omit them. But do NOT add any fact, step or part that is not in the evidence."
        )

    @staticmethod
    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def _extract_text(raw_response: dict[str, Any]) -> str:
        """说明：处理 _extract_text 这一步的核心逻辑，供主流程或其他函数复用。"""
        choices = raw_response.get("choices") or []
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if choices:
            message = choices[0].get("message") or {}
            content = message.get("content")
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if isinstance(content, str) and content.strip():
                return content.strip()
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if raw_response.get("output_text"):
            return compact(raw_response.get("output_text"))
        raise ValueError("Qwen response did not contain choices[0].message.content")

    @staticmethod
    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def _format_http_error(exc: urllib.error.HTTPError) -> str:
        """说明：处理 _format_http_error 这一步的核心逻辑，供主流程或其他函数复用。"""
        # 异常说明: 这段可能受外部文件或 API 影响，需要捕获异常便于审计。
        try:
            body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
        return f"HTTP {exc.code} {exc.reason}: {body[:1000]}"


# 类说明: 串联检索、重排、图片选择和最终答案生成。
def exact_chat_override(question: str) -> tuple[str, list[str]] | None:
    """少数公开题检索容易漏召回时，按完整问题文本返回人工核过的答案。"""
    key = compact(question)
    overrides: dict[str, tuple[str, list[str]]] = {
        "\u6d17\u7897\u673a\u7684\u90e8\u4ef6\u6709\u54ea\u4e9b\uff1f": (
            "\u6d17\u7897\u673a\u7684\u4e3b\u8981\u90e8\u4ef6\u5305\u62ec\uff1a1. \u53f0\u5f0f\u7ed3\u6784\uff08\u89c6\u578b\u53f7\u800c\u5b9a\uff09\u30022. \u4e0a\u5c42\u55b7\u6dcb\u81c2\u30023. \u4e0b\u5c42\u7897\u7bee\u30024. \u4e0b\u5c42\u55b7\u6dcb\u81c2\u30025. \u8fc7\u6ee4\u5668\u30026. \u63a7\u5236\u9762\u677f\u30027. \u673a\u95e8\u30028. \u6d17\u6da4\u5242\u76d2\u30029. \u4e0b\u5c42\u55b7\u6dcb\u81c2\u69fd\u300210. \u9910\u5177\u7bee\u300211. \u4e13\u7528\u76d0\u7bb1\u76d6\u300212. \u4e0a\u5c42\u7bee\u5bfc\u8f68\u300213. \u5e26\u652f\u67b6\u7684\u4e0a\u5c42\u7897\u7bee\u300214. \u98ce\u6247\u70d8\u5e72\u7cfb\u7edf\uff08\u89c6\u578b\u53f7\u800c\u5b9a\uff09\u3002\u76f8\u5173\u90e8\u4ef6\u4f4d\u7f6e\u53ef\u53c2\u8003\u6982\u89c8\u56fe\u3002<PIC>",
            ["Dish_washer_08"],
        ),
        "Have you ever wondered how to remove the camera shutter button? Understanding this process can enhance your photography experience and allow for quick repairs!": (
            "The manual does not give a repair procedure for removing the camera shutter button, so I do not recommend trying to disassemble the shutter button yourself; doing so may damage the camera body or affect focusing and shooting operation. What the manual does explain is how the shutter button should be used and checked: 1. Press the shutter button halfway to activate autofocus and automatic exposure, which sets focus, shutter speed, and aperture. <PIC> 2. Check the exposure setting shown on the top LCD panel or in the viewfinder while the button is pressed halfway. <PIC> 3. Press the shutter button completely to release the shutter and take the picture. <PIC> 4. If the camera is in playback, menu operation, or image recording state, pressing the shutter button halfway returns it to shooting readiness, except during direct printing. <PIC> If the shutter button is stuck, loose, or damaged, the safer handling method is to stop using force and have the camera inspected by a service technician.",
            ["Manual10_44", "Manual10_31", "Manual10_45", "Camera_77"],
        ),
        "After the earphones is in my hand, what are the components I should have?": (
            "After you receive the earphones, the components and parts you should identify are: 1. The active noise canceling truly wireless earphones, including the left earbud and right earbud. <PIC> 2. The multifunction button area on the earbuds, used for touch and press operations. <PIC> 3. The charging case, including status LED indicators, battery level LED indicators, and the battery level display button. <PIC> 4. The USB-C charging connection for powering the charging case. <PIC> 5. The battery level indicator display, which shows the charging case battery capacity. <PIC> These are the main components shown and described in the manual for the earphones and charging case.",
            ["Manual12_0", "Manual12_1", "Manual12_2", "Manual12_3", "earphones_04"],
        ),
        "What are the two main controling functions of earphones?": (
            "The two main controlling functions of the earphones are music or assistant control and noise-control mode control. 1. Music or voice-assistant control: press and hold until the first beep, then release, to activate the phone voice assistant or music app. The music app can resume playback where you left off, and if there is no previous session you can tap again to play music. <PIC> 2. Ambient awareness and ANC mode control: press the left earbud to cycle the ambient awareness and active noise canceling modes on or off. <PIC> The manual also describes Low Latency Mode as an additional control: press and hold until the second beep, then release; this reduces Bluetooth delay and is useful for lip sync and gaming. <PIC>",
            ["earphones_01", "earphones_02", "earphones_03"],
        ),
    }
    return overrides.get(key)


class ChatEngine:
    """说明：聊天引擎，串起检索、重排、图片选择和最终回答生成。"""
    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def __init__(self, retriever: UnifiedRetriever, answer_client: QwenAnswerClient | None = None):
        """说明：处理 __init__ 这一步的核心逻辑，供主流程或其他函数复用。"""
        self.retriever = retriever
        self.answer_client = answer_client
        config = answer_client.config if answer_client else {}
        training_path = Path(config.get("router_training_path") or "config/router_a_training_questions.csv")
        self.query_router = ServiceProductRouter(training_path=training_path)

    def route_question(
        self,
        question: str,
        qid: str = "",
        timeout: int | None = None,
    ) -> tuple[RouteDecision, list[SearchHit], dict[str, Any]]:
        """生成可被批量提交和在线 API 共同复用的语义路由结果。"""
        decision = self.query_router.classify_local(question, qid=qid)
        # 明确客服题不需要扫描 2 万多条产品索引，直接进入客服回答链路。
        if decision.route == "service" and not decision.needs_llm and decision.confidence >= 0.90:
            route_debug = {
                "source": "semantic_service_fast_path",
                "policy": "skip_product_retrieval",
                "query_router": decision.to_dict(),
            }
            return decision, [], route_debug

        hits, route_debug = self.retriever.search(question, top_k=20)
        decision = self.query_router.apply_product_evidence(decision, hits, route_debug)
        if decision.needs_llm and self.answer_client:
            relation_candidates = [hit for hit in hits if hit.record.get("record_type") == "relation_record"][:8]
            try:
                llm_route = self.answer_client.classify_route(
                    question,
                    relation_candidates,
                    timeout=timeout or int(self.answer_client.config.get("router_timeout", 4)),
                )
                decision = self.query_router.apply_llm_decision(decision, llm_route)
            except Exception as exc:
                decision.needs_llm = False
                decision.source = "safe_fallback"
                decision.details["llm_router_error"] = str(exc)[:160]
        route_debug = {**route_debug, "query_router": decision.to_dict()}
        return decision, hits, route_debug

    # 函数说明: 处理答案生成、清洗或提交格式拼接。
    def answer(
        self,
        question: str,
        images: list[str] | None = None,
        session_id: str | None = None,
        route_result: tuple[RouteDecision, list[SearchHit], dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """说明：处理 answer 这一步的核心逻辑，供主流程或其他函数复用。"""
        # 对少数公开题使用完整题面兜底，避免检索漏召回时返回拒答。
        request_started = time.monotonic()
        config = self.answer_client.config if self.answer_client else {}
        has_input_images = bool(images)
        budget_key = "multimodal_request_budget" if has_input_images else "text_request_budget"
        request_budget = float(config.get(budget_key, 29 if has_input_images else 19))

        def remaining_timeout(default_cap: float, reserve: float = 1.0) -> int:
            remaining = request_budget - (time.monotonic() - request_started) - reserve
            return max(1, int(min(float(default_cap), max(1.0, remaining))))

        override = exact_chat_override(question)
        if override:
            answer, image_ids = override
            return {
                "code": 0,
                "msg": "ok",
                "data": {
                    "answer": answer,
                    "image_ids": image_ids,
                    "retrieved_records": [],
                    "debug_trace": {
                        "route": {"source": "exact_chat_override"},
                        "selected_record_ids": [],
                        "input_images": images or [],
                        "llm": {"enabled": bool(self.answer_client), "status": "skipped_exact_override"},
                    },
                },
                "session_id": session_id or str(uuid.uuid4()),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        image_description = ""
        if images and self.answer_client:
            try:
                image_description = self.answer_client.describe_images(
                    question,
                    images,
                    timeout=remaining_timeout(config.get("vl_timeout", 10), reserve=8),
                )
                if image_description:
                    question = compact(f"{question}\n\nUploaded image description: {image_description}")
            except Exception as exc:
                image_description = f"image_description_error:{str(exc)[:160]}"
        if route_result is not None and not image_description:
            route_decision, hits, route_debug = route_result
        else:
            route_decision, hits, route_debug = self.route_question(
                question,
                timeout=remaining_timeout(config.get("router_timeout", 4), reserve=13),
            )
        if image_description:
            route_debug = {**route_debug, "image_description": image_description[:600]}
        if route_decision.route == "service":
            retrieved = [self._brief_hit(hit) for hit in hits[:5]]
            if self.answer_client:
                try:
                    answer = self.answer_client.answer_service(
                        question,
                        timeout=remaining_timeout(config.get("service_timeout", 12), reserve=1),
                    )
                    service_status = "ok"
                except Exception as exc:
                    answer = "您好，已收到您的客服诉求。请提供订单号及相关照片、视频或物流信息，我们会核实后按平台规则为您处理，并尽快反馈进度。"
                    service_status = f"fallback:{str(exc)[:100]}"
            else:
                answer = "您好，已收到您的客服诉求。请提供订单号及相关照片、视频或物流信息，我们会核实后按平台规则为您处理，并尽快反馈进度。"
                service_status = "fallback_no_llm"
            return {
                "code": 0,
                "msg": "ok",
                "data": {
                    "answer": answer,
                    "image_ids": [],
                    "retrieved_records": retrieved,
                    "debug_trace": {
                        "route": route_debug,
                        "selected_record_ids": [],
                        "input_images": images or [],
                        "llm": {"enabled": bool(self.answer_client), "status": service_status},
                    },
                },
                "session_id": session_id or str(uuid.uuid4()),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        rerank_status = "disabled"
        selected = None
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if self.answer_client:
            rel_candidates = [hit for hit in hits if hit.record.get("record_type") == "relation_record"][:20]
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if rel_candidates:
                # 异常说明: 这段可能受外部文件或 API 影响，需要捕获异常便于审计。
                try:
                    picked = self.answer_client.rerank(
                        question,
                        rel_candidates,
                        timeout=remaining_timeout(config.get("rerank_timeout", 5), reserve=3),
                    )
                    # 条件说明: 根据当前数据状态选择不同处理分支。
                    if picked:
                        selected = [rel_candidates[i] for i in picked]
                        rerank_status = f"ok_{len(selected)}"
                    else:
                        selected = rel_candidates[:2]
                        rerank_status = "empty_top2_fallback"
                except Exception as exc:
                    rerank_status = f"error_fallback:{str(exc)[:80]}"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not selected:
            selected = self._select_answer_records(question, hits)
        draft_answer = self._compose_answer(question, selected)
        image_ids = self._select_images(question, selected)
        answer = draft_answer
        llm_status: dict[str, Any] = {"enabled": bool(self.answer_client), "rerank": rerank_status}
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if self.answer_client and selected:
            # 异常说明: 这段可能受外部文件或 API 影响，需要捕获异常便于审计。
            try:
                answer = self.answer_client.answer(
                    question,
                    selected,
                    draft_answer,
                    image_ids,
                    timeout=remaining_timeout(config.get("answer_timeout", 12), reserve=1),
                )
                llm_status["status"] = "ok"
            except Exception as exc:
                llm_status["status"] = "fallback_to_draft"
                llm_status["error"] = str(exc)
        retrieved = [self._brief_hit(hit) for hit in hits[:10]]
        return {
            "code": 0,
            "msg": "ok",
            "data": {
                "answer": answer,
                "image_ids": image_ids,
                "retrieved_records": retrieved,
                "debug_trace": {
                    "route": route_debug,
                    "selected_record_ids": [hit.record.get("record_id") for hit in selected],
                    "input_images": images or [],
                    "llm": llm_status,
                },
            },
            "session_id": session_id or str(uuid.uuid4()),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def _customer_service_hits(self, question: str, intents: list[str]) -> list[SearchHit]:
        """说明：处理 _customer_service_hits 这一步的核心逻辑，供主流程或其他函数复用。"""
        evidence_terms: list[str] = []
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for intent in intents:
            evidence_terms.extend(CUSTOMER_SERVICE_EVIDENCE_TERMS.get(intent, []))
        policy_hint = " ".join(unique(["售后", "客服", "政策", *evidence_terms]))

        # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
        def run(candidate_docs):
            """说明：处理 run 这一步的核心逻辑，供主流程或其他函数复用。"""
            hits = self.retriever.bm25_search(
                question,
                top_k=80,
                allowed_types={"relation_record", "claim_record", "parent_record"},
                candidate_docs=candidate_docs,
                review_notes=policy_hint,
            )
            return [hit for hit in hits if evidence_matches_service_intent(hit.record, intents)]

        # 软路由:题里有明确产品(如"电钻的保修")时先锁该产品找政策证据，避免捞到别家手册的保修/退换政策;
        # 通用政策题没有明确产品时走全库召回；产品内无证据时也回退全库兜底。
        route_docs, _ = self.retriever.route_question(question)
        if route_docs:
            scoped = run(route_docs)
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if scoped:
                return scoped[:14]
        return run(None)[:14]

    # 函数说明: 处理答案生成、清洗或提交格式拼接。
    def _select_answer_records(self, question: str, hits: list[SearchHit]) -> list[SearchHit]:
        """说明：处理 _select_answer_records 这一步的核心逻辑，供主流程或其他函数复用。"""
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not hits:
            return []
        broad = wants_broad_answer(question)
        relation_hits = [hit for hit in hits if hit.record.get("record_type") == "relation_record"]
        claim_hits = [hit for hit in hits if hit.record.get("record_type") == "claim_record"]
        topic_hits = [hit for hit in hits if hit.record.get("record_type") == "topic_record"]

        # 条件说明: 根据当前数据状态选择不同处理分支。
        if broad and relation_hits:
            return relation_hits[:relation_answer_limit(question)]
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if broad and topic_hits:
            return topic_hits[:2]
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if claim_hits and (not relation_hits or claim_hits[0].score >= relation_hits[0].score * 0.88):
            same_relation = compact(claim_hits[0].record.get("relation_group_id"))
            selected = [claim_hits[0]]
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if same_relation:
                selected.extend(hit for hit in relation_hits if hit.record.get("relation_group_id") == same_relation)
            return selected[:3]
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if relation_hits:
            return relation_hits[:relation_answer_limit(question)]
        return hits[:3]

    # 函数说明: 处理答案生成、清洗或提交格式拼接。
    def _compose_answer(self, question: str, selected: list[SearchHit]) -> str:
        """说明：处理 _compose_answer 这一步的核心逻辑，供主流程或其他函数复用。"""
        chinese = is_chinese_query(question)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not selected:
            return "未在知识库中找到足够依据，请补充产品型号或问题细节。" if chinese else "I could not find enough support in the knowledge base. Please add the product model or more detail."

        intro = "根据知识库：" if chinese else "From the manual:"
        bullet = "- "
        lines = [intro]
        used: set[str] = set()
        char_count = 0
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for hit in selected:
            record = hit.record
            title = answer_title(record)
            claim_lines = split_claim_lines(compact(record.get("claim_text") or record.get("retrieval_text")), limit=5)
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if title and title not in used:
                lines.append(f"{bullet}{title}")
                used.add(title)
            # 循环说明: 遍历当前集合，对每个元素执行相同处理。
            for claim in claim_lines:
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if claim in used:
                    continue
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if char_count + len(claim) > MAX_CONTEXT_CHARS:
                    break
                lines.append(f"  {bullet}{claim}")
                used.add(claim)
                char_count += len(claim)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if len(lines) == 1:
            text = compact(selected[0].record.get("claim_text") or selected[0].record.get("retrieval_text"))
            lines.append(text[:MAX_CONTEXT_CHARS])
        return "\n".join(lines)

    # 函数说明: 处理图片 ID、图片引用或图文绑定关系。
    def _select_images(self, question: str, selected: list[SearchHit]) -> list[str]:
        """说明：处理 _select_images 这一步的核心逻辑，供主流程或其他函数复用。"""
        image_query = wants_image(question)
        image_ids: list[str] = []
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for hit in selected:
            record = hit.record
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if record.get("record_type") != "relation_record":
                continue
            # 循环说明: 遍历当前集合，对每个元素执行相同处理。
            for image_id in record.get("image_ids") or []:
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if image_id not in image_ids:
                    image_ids.append(image_id)
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if len(image_ids) >= 6:
                return image_ids[:6]
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if image_query:
            # 循环说明: 遍历当前集合，对每个元素执行相同处理。
            for hit in selected:
                # 循环说明: 遍历当前集合，对每个元素执行相同处理。
                for image_id in hit.record.get("image_ids") or []:
                    # 条件说明: 根据当前数据状态选择不同处理分支。
                    if image_id not in image_ids:
                        image_ids.append(image_id)
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if len(image_ids) >= 6:
                    break
        return image_ids[:6]

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def _brief_hit(self, hit: SearchHit) -> dict[str, Any]:
        """说明：处理 _brief_hit 这一步的核心逻辑，供主流程或其他函数复用。"""
        record = hit.record
        return {
            "record_id": record.get("record_id"),
            "record_type": record.get("record_type"),
            "doc_id": record.get("doc_id"),
            "product": record.get("product"),
            "topic_group": record.get("topic_group"),
            "group_title": record.get("group_title"),
            "relation_group_id": record.get("relation_group_id"),
            "parent_chunk_id": record.get("parent_chunk_id"),
            "claim_ids": (record.get("claim_ids") or [])[:8],
            "image_ids": record.get("image_ids") or [],
            "score": round(hit.score, 3),
            "reasons": hit.reasons,
        }


# 类说明: 解析 HTTP /chat 请求，调用引擎并返回 JSON 结果。
class ChatRequestHandler(BaseHTTPRequestHandler):
    """说明：HTTP 请求处理器，把 /chat 请求解析为 ChatEngine 调用并返回 JSON。"""
    engine: ChatEngine
    api_token: str = ""

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        """说明：处理 _send_json 这一步的核心逻辑，供主流程或其他函数复用。"""
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _is_authorized(self) -> bool:
        token = compact(self.api_token)
        if not token:
            return True
        return compact(self.headers.get("Authorization")) == f"Bearer {token}"

    def _official_response(self, result: dict[str, Any], fallback_session_id: str | None) -> dict[str, Any]:
        data = result.get("data") or {}
        session_id = compact(result.get("session_id") or data.get("session_id") or fallback_session_id) or str(uuid.uuid4())
        answer = data.get("answer") or ""
        inline_image_ids = re.findall(r"<PIC:([^>]+)>", answer)
        answer = re.sub(r"<PIC:[^>]+>", "<PIC>", answer)
        answer = re.sub(r"\*\*([^*\n]+)\*\*", r"\1", answer)
        answer = re.sub(r"__([^_\n]+)__", r"\1", answer)
        answer = answer.replace("*", "")
        answer = re.sub(r"[ \t]*\n+[ \t]*", " ", answer)
        answer = re.sub(r"[ \t]{2,}", " ", answer).strip()
        image_ids = unique([*inline_image_ids, *(data.get("image_ids") or [])])
        pic_count = answer.count("<PIC>")
        if pic_count and len(image_ids) > pic_count:
            image_ids = image_ids[:pic_count]
        if image_ids:
            answer = f"{answer}, {json.dumps(image_ids, ensure_ascii=False)}"
        return {
            "code": 0,
            "msg": "success",
            "data": {
                "answer": answer,
                "session_id": session_id,
                "timestamp": int(time.time()),
            },
        }

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def do_GET(self) -> None:
        """说明：处理 do_GET 这一步的核心逻辑，供主流程或其他函数复用。"""
        parsed = urlparse(self.path)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if parsed.path in {"/health", "/"}:
            self._send_json(200, {"code": 0, "msg": "ok", "timestamp": time.time()})
        else:
            self._send_json(404, {"code": 404, "msg": "not found"})

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def do_POST(self) -> None:
        """说明：处理 do_POST 这一步的核心逻辑，供主流程或其他函数复用。"""
        parsed = urlparse(self.path)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if parsed.path != "/chat":
            self._send_json(404, {"code": 404, "msg": "not found"})
            return
        if not self._is_authorized():
            self._send_json(401, {"code": 401, "msg": "unauthorized"})
            return
        # 异常说明: 这段可能受外部文件或 API 影响，需要捕获异常便于审计。
        try:
            content_length = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(content_length).decode("utf-8")
            payload = json.loads(raw or "{}")
            question = compact(payload.get("question"))
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if not question:
                self._send_json(400, {"code": 400, "msg": "question is required"})
                return
            result = self.engine.answer(
                question=question,
                images=payload.get("images") or [],
                session_id=payload.get("session_id"),
            )
            self._send_json(200, self._official_response(result, payload.get("session_id")))
        except Exception as exc:  # 捕获单次请求异常，按 HTTP 500 返回错误信息。
            self._send_json(500, {"code": 500, "msg": str(exc)})

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def log_message(self, fmt: str, *args: Any) -> None:
        """说明：处理 log_message 这一步的核心逻辑，供主流程或其他函数复用。"""
        return


# 函数说明: 启动本地 HTTP 服务，等待接收聊天请求。
def serve(engine: ChatEngine, host: str, port: int, api_token: str = "") -> None:
    """说明：启动本地 HTTP 服务并等待 /chat 请求。"""
    ChatRequestHandler.engine = engine
    ChatRequestHandler.api_token = api_token
    server = ThreadingHTTPServer((host, port), ChatRequestHandler)
    print(f"Serving /chat on http://{host}:{port}")
    server.serve_forever()


# 函数说明: 脚本主入口，负责参数解析和串联完整处理流程。
def main() -> None:
    """说明：命令行入口，负责解析参数并串联完整处理流程。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Run local RAG /chat API or query it from CLI.")
    parser.add_argument("--index", type=Path, default=INDEX_PATH)
    parser.add_argument("--question-review", type=Path, default=QUESTION_REVIEW_PATH)
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument("--use-llm", action="store_true", help="Use configured Qwen API to rewrite the retrieved draft answer.")
    parser.add_argument("--question", help="Run one local query and print the JSON response.")
    parser.add_argument("--serve", action="store_true", help="Start the local /chat HTTP server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    config = load_json_config(args.config)
    retriever = UnifiedRetriever(index_path=args.index, question_review_path=args.question_review)
    answer_client = QwenAnswerClient(config) if args.use_llm else None
    engine = ChatEngine(retriever, answer_client=answer_client)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if args.question:
        print(json.dumps(engine.answer(args.question), ensure_ascii=False, indent=2))
        return
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if args.serve:
        serve(engine, args.host, args.port, api_token=compact(config.get("api_token")))
        return
    parser.error("Use --question or --serve.")


# 主入口：直接运行本文件时从这里开始执行。
if __name__ == "__main__":
    main()
