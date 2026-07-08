#!/usr/bin/env python3
"""客服题与产品题的共享语义路由器。

路由分三层：字符 n-gram 本地分类、产品知识库证据校正、模糊题千问裁决。
题号只进入调试信息，不参与预测，因此 B 榜重新编号不会改变分类结果。
"""
from __future__ import annotations

import csv
import json
import math
import random
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


DEFAULT_TRAINING_PATH = Path("config/router_a_training_questions.csv")

# 高精度业务词只负责纠偏，不单独决定全部问题。
SERVICE_TERMS = {
    "物流", "快递", "揽收", "派送", "收货", "发货", "运费", "乡镇", "偏远地区",
    "订单", "退款", "退货", "换货", "退换", "发票", "税号", "抬头", "投诉",
    "少发", "漏发", "补发", "破损", "假货", "二手", "差价", "催单", "客服",
    "七天无理由", "7天无理由", "维修单", "售后维修", "维修人员", "维修不彻底",
    "签收", "拒收", "到账", "原路退回", "优惠券", "安装乱收费",
}

PRODUCT_TERMS = {
    "怎么使用", "如何使用", "如何安装", "怎么安装", "操作步骤", "使用步骤", "组成部件",
    "主要部件", "规格参数", "指示灯", "故障代码", "错误代码", "保养", "清洁", "更换滤网",
    "充电", "开机", "关机", "启动", "关闭发动机", "接线", "端子", "按钮", "模式", "传感器",
    "说明书", "安全警告", "注意事项", "无法启动", "不工作", "不制冷", "不排水",
}

SERVICE_PATTERNS = (
    re.compile(r"(物流|快递).*(待揽收|没更新|不到|丢失|延误|催|多久)"),
    re.compile(r"(退|换|退款|补发|赔偿|发票|投诉|拒收|运费|差价).*(怎么|如何|可以|多久|处理|承担|到账)"),
    re.compile(r"(维修后|售后维修).*(又|再次|同样|不到|不彻底|责任|免费)"),
    re.compile(r"(少发|漏发|缺件|包装破损|运输破损|假货|二手|虚假宣传)"),
    re.compile(r"(发票|开票|税号|发票抬头)"),
    re.compile(r"(送到|配送|发货).*(乡镇|农村|偏远地区)"),
    re.compile(r"(生产日期|出厂日期|保质期).*(什么|何时|什么时候|多久|查看)"),
    re.compile(r"(换|更换).*(大|小|尺寸|尺码).*(能|可以|差价|处理)"),
    re.compile(r"(纸质版|电子版|说明书).*(纸质|电子|提供|获取|哪里|在哪)"),
)

PRODUCT_PATTERNS = (
    re.compile(r"(故障|错误|警报|报警)?代码\s*[A-Za-z0-9-]+"),
    re.compile(r"[A-Za-z]\d+.*(故障|错误|代码|警报|报警)"),
    re.compile(r"(如何|怎么|怎样).*(安装|操作|使用|启动|关闭|清洁|保养|连接|配对|拆卸|更换|检查|排查)"),
    re.compile(r"(部件|组件|规格|参数|尺寸|模式|按键|按钮|指示灯).*(哪些|什么|含义|作用|是多少|怎么)"),
)

# 训练集之外再加入容易混淆的边界样本，重点区分“售后责任”和“产品维修步骤”。
SEED_EXAMPLES = [
    ("物流一直显示待揽收，是什么原因？", "service"),
    ("商品可以送到乡镇吗，需要额外运费吗？", "service"),
    ("维修后不到十天又出现同样故障，该怎么处理？", "service"),
    ("收到商品发现少了一个配件，可以补发吗？", "service"),
    ("包装破损但商品正常，应该拒收还是申请售后？", "service"),
    ("退款审核通过后多久原路到账？", "service"),
    ("安装人员额外收费，我应该向哪里投诉？", "service"),
    ("商品出现质量问题，退换货运费由谁承担？", "service"),
    ("洗碗机出现E4错误代码怎么排查？", "product"),
    ("电钻指示灯闪烁分别代表什么含义？", "product"),
    ("洗碗机不排水，应该检查哪些部件？", "product"),
    ("如何安装空气净化器的滤网？", "product"),
    ("发电机无法启动，怎样检查火花塞和燃油？", "product"),
    ("相机快门按钮半按和全按分别有什么作用？", "product"),
    ("产品手册规定的保修期限是多久？", "product"),
    ("说明书中有哪些安全警告？", "product"),
]


@dataclass
class RouteDecision:
    """记录最终路由，以及本地模型、检索和千问各自提供的证据。"""

    route: str
    category: str
    confidence: float
    service_probability: float
    product_evidence: float = 0.0
    source: str = "local_model"
    reason: str = ""
    qid: str = ""
    needs_llm: bool = False
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ServiceProductRouter:
    """使用本地监督模型快速分类，并用检索证据与千问处理边界问题。"""

    def __init__(self, training_path: Path = DEFAULT_TRAINING_PATH):
        self.training_path = training_path
        self.pipeline = None
        self.builtin_weights: dict[str, float] = {}
        self.builtin_idf: dict[str, float] = {}
        self.builtin_bias = 0.0
        self.model_backend = "uninitialized"
        self.training_error = ""
        self._fit()

    def _fit(self) -> None:
        try:
            from sklearn.feature_extraction.text import TfidfVectorizer
            from sklearn.linear_model import LogisticRegression
            from sklearn.pipeline import Pipeline

            samples = self._read_training_rows()
            samples.extend(SEED_EXAMPLES)
            texts = [text for text, _ in samples]
            labels = [label for _, label in samples]
            if len(set(labels)) < 2:
                raise ValueError("router training data must contain service and product labels")
            self.pipeline = Pipeline(
                [
                    (
                        "tfidf",
                        TfidfVectorizer(
                            analyzer="char",
                            ngram_range=(2, 5),
                            min_df=1,
                            sublinear_tf=True,
                            max_features=40000,
                        ),
                    ),
                    (
                        "classifier",
                        LogisticRegression(
                            C=4.0,
                            class_weight="balanced",
                            max_iter=2000,
                            random_state=2026,
                        ),
                    ),
                ]
            )
            self.pipeline.fit(texts, labels)
            self.model_backend = "sklearn_logistic_regression"
        except Exception as exc:
            self.pipeline = None
            self.training_error = str(exc)
            samples = self._read_training_rows()
            samples.extend(SEED_EXAMPLES)
            self._fit_builtin(samples)

    @staticmethod
    def _char_ngrams(text: str) -> set[str]:
        normalized = re.sub(r"\s+", "", text.lower())
        return {
            normalized[index : index + size]
            for size in range(2, 6)
            for index in range(max(0, len(normalized) - size + 1))
        }

    def _builtin_vector(self, text: str) -> dict[str, float]:
        values = {gram: self.builtin_idf[gram] for gram in self._char_ngrams(text) if gram in self.builtin_idf}
        norm = math.sqrt(sum(value * value for value in values.values())) or 1.0
        return {gram: value / norm for gram, value in values.items()}

    def _fit_builtin(self, samples: list[tuple[str, str]]) -> None:
        """第三方机器学习库不可用时，训练无依赖的稀疏字符 n-gram 逻辑回归。"""
        if not samples:
            self.model_backend = "rules_only"
            return
        documents = [self._char_ngrams(text) for text, _ in samples]
        document_frequency: Counter[str] = Counter()
        for grams in documents:
            document_frequency.update(grams)
        total = len(documents)
        self.builtin_idf = {
            gram: math.log((1.0 + total) / (1.0 + count)) + 1.0
            for gram, count in document_frequency.items()
        }
        vectors = [self._builtin_vector(text) for text, _ in samples]
        labels = [1.0 if label == "service" else 0.0 for _, label in samples]
        service_count = max(1, sum(labels))
        product_count = max(1, len(labels) - int(service_count))
        class_weight = {1.0: len(labels) / (2.0 * service_count), 0.0: len(labels) / (2.0 * product_count)}

        weights: dict[str, float] = {}
        bias = 0.0
        order = list(range(len(samples)))
        rng = random.Random(2026)
        for epoch in range(32):
            rng.shuffle(order)
            learning_rate = 0.18 / (1.0 + epoch * 0.10)
            for index in order:
                vector = vectors[index]
                target = labels[index]
                score = bias + sum(weights.get(feature, 0.0) * value for feature, value in vector.items())
                score = max(-20.0, min(20.0, score))
                probability = 1.0 / (1.0 + math.exp(-score))
                error = (target - probability) * class_weight[target]
                bias += learning_rate * error
                for feature, value in vector.items():
                    current = weights.get(feature, 0.0)
                    weights[feature] = current + learning_rate * (error * value - 0.0002 * current)
        self.builtin_weights = weights
        self.builtin_bias = bias
        self.model_backend = "builtin_char_ngram_logistic"

    def _read_training_rows(self) -> list[tuple[str, str]]:
        if not self.training_path.exists():
            return []
        rows: list[tuple[str, str]] = []
        with self.training_path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                question = self._clean_text(row.get("question") or "")
                label = str(row.get("label") or "").strip().lower()
                if question and label in {"service", "product"}:
                    rows.append((question, label))
        return rows

    @staticmethod
    def _clean_text(text: str) -> str:
        text = str(text or "").replace("\r", " ").replace("\n", " ")
        text = text.strip().strip('"').strip()
        return re.sub(r"\s+", " ", text)

    @staticmethod
    def _term_score(question: str, terms: set[str]) -> float:
        lowered = question.lower()
        matches = sum(1 for term in terms if term.lower() in lowered)
        return min(1.0, matches / 2.0)

    @staticmethod
    def _pattern_hit(question: str, patterns: tuple[re.Pattern[str], ...]) -> bool:
        return any(pattern.search(question) for pattern in patterns)

    def _model_probability(self, question: str) -> float:
        if self.pipeline is not None:
            probabilities = self.pipeline.predict_proba([question])[0]
            classes = list(self.pipeline.classes_)
            return float(probabilities[classes.index("service")])
        if self.builtin_weights:
            vector = self._builtin_vector(question)
            score = self.builtin_bias + sum(self.builtin_weights.get(feature, 0.0) * value for feature, value in vector.items())
            score = max(-20.0, min(20.0, score))
            return 1.0 / (1.0 + math.exp(-score))
        return 0.5

    def classify_local(self, question: str, qid: str = "") -> RouteDecision:
        """本地分类不使用题号；规则仅校正监督模型在明显业务词上的置信度。"""

        cleaned = self._clean_text(question)
        model_probability = self._model_probability(cleaned)
        service_terms = self._term_score(cleaned, SERVICE_TERMS)
        product_terms = self._term_score(cleaned, PRODUCT_TERMS)
        service_pattern = self._pattern_hit(cleaned, SERVICE_PATTERNS)
        product_pattern = self._pattern_hit(cleaned, PRODUCT_PATTERNS)

        probability = model_probability
        if service_pattern:
            probability = max(probability, 0.94)
        elif service_terms >= 1.0:
            probability = max(probability, 0.88)
        elif service_terms > 0:
            probability = max(probability, 0.72)

        if product_pattern and not service_pattern:
            probability = min(probability, 0.06)
        elif product_terms >= 1.0:
            probability = min(probability, 0.12)
        elif product_terms > 0 and not service_pattern:
            probability = min(probability, 0.28)

        # 模型非常确定时直接返回；中间区域交给产品检索证据继续判断。
        if probability >= 0.84:
            route, confidence, needs_llm = "service", probability, False
        elif probability <= 0.16:
            route, confidence, needs_llm = "product", 1.0 - probability, False
        else:
            route = "service" if probability >= 0.5 else "product"
            confidence = max(probability, 1.0 - probability)
            needs_llm = True

        return RouteDecision(
            route=route,
            category=route if not needs_llm else "uncertain",
            confidence=round(confidence, 4),
            service_probability=round(probability, 4),
            source="local_model",
            reason="字符 n-gram 分类，并用高精度业务/产品语义纠偏",
            qid=str(qid or ""),
            needs_llm=needs_llm,
            details={
                "model_service_probability": round(model_probability, 4),
                "service_term_score": round(service_terms, 4),
                "product_term_score": round(product_terms, 4),
                "service_pattern": service_pattern,
                "product_pattern": product_pattern,
                "model_backend": self.model_backend,
                "training_error": self.training_error,
            },
        )

    @staticmethod
    def product_evidence(hits: list[Any], route_debug: dict[str, Any] | None = None) -> tuple[float, dict[str, Any]]:
        """用同一手册集中度、原词覆盖和显式产品命中衡量产品证据，避免只看 BM25 最高分。"""

        route_debug = route_debug or {}
        relation_hits = [hit for hit in hits if getattr(hit, "record", {}).get("record_type") == "relation_record"]
        candidates = relation_hits[:8] or hits[:8]
        if not candidates:
            return 0.0, {"reason": "no_product_hits"}

        doc_counts: dict[str, int] = {}
        meaningful = 0
        exact_hint = False
        top_score = float(getattr(candidates[0], "score", 0.0) or 0.0)
        second_score = float(getattr(candidates[1], "score", 0.0) or 0.0) if len(candidates) > 1 else 0.0
        for hit in candidates:
            record = getattr(hit, "record", {})
            doc_id = str(record.get("doc_id") or "")
            if doc_id:
                doc_counts[doc_id] = doc_counts.get(doc_id, 0) + 1
            reasons = list(getattr(hit, "reasons", []) or [])
            if any(str(reason).startswith("coverage:") for reason in reasons):
                meaningful += 1
            if "exact_question_hint" in reasons:
                exact_hint = True

        concentration = max(doc_counts.values(), default=0) / max(1, len(candidates))
        coverage = meaningful / max(1, len(candidates))
        margin = 0.0 if top_score <= 0 else max(0.0, min(1.0, (top_score - second_score) / top_score))
        explicit = route_debug.get("source") in {"explicit_product_mention", "question_review"}
        evidence = 0.45 * concentration + 0.30 * coverage + 0.15 * margin
        if explicit:
            evidence += 0.25
        if exact_hint:
            evidence += 0.35
        evidence = min(1.0, evidence)
        return round(evidence, 4), {
            "doc_concentration": round(concentration, 4),
            "coverage": round(coverage, 4),
            "score_margin": round(margin, 4),
            "explicit_product_route": explicit,
            "exact_question_hint": exact_hint,
            "top_docs": sorted(doc_counts.items(), key=lambda item: item[1], reverse=True)[:3],
        }

    def apply_product_evidence(
        self,
        decision: RouteDecision,
        hits: list[Any],
        route_debug: dict[str, Any] | None = None,
    ) -> RouteDecision:
        evidence, evidence_debug = self.product_evidence(hits, route_debug)
        decision.product_evidence = evidence
        decision.details["product_evidence"] = evidence_debug

        service_probability = decision.service_probability
        strong_service_pattern = bool(decision.details.get("service_pattern"))
        product_pattern = bool(decision.details.get("product_pattern"))
        if service_probability >= 0.90 and strong_service_pattern and not product_pattern:
            decision.route = "service"
            decision.category = "service"
            decision.confidence = round(service_probability, 4)
            decision.reason = "明确的订单、物流或售后处理语义"
            decision.needs_llm = False
        elif evidence >= 0.82 and service_probability < 0.78:
            decision.route = "product"
            decision.category = "product"
            decision.confidence = round(max(evidence, 1.0 - service_probability), 4)
            decision.source = "local_model+product_evidence"
            decision.reason = "产品检索证据高度集中且客服语义不强"
            decision.needs_llm = False
        elif service_probability >= 0.78 and evidence >= 0.72:
            decision.category = "mixed"
            decision.route = "service" if service_probability >= evidence else "product"
            decision.confidence = round(max(service_probability, evidence), 4)
            decision.source = "local_model+product_evidence"
            decision.reason = "客服诉求和产品证据同时较强，按主诉求路由"
            decision.needs_llm = True
        elif service_probability >= 0.84 and evidence < 0.72:
            decision.route = "service"
            decision.category = "service"
            decision.confidence = round(service_probability, 4)
            decision.needs_llm = False
        elif service_probability <= 0.20 and evidence >= 0.50:
            decision.route = "product"
            decision.category = "product"
            decision.confidence = round(max(1.0 - service_probability, evidence), 4)
            decision.needs_llm = False
        else:
            decision.category = "uncertain"
            decision.needs_llm = True
        return decision

    @staticmethod
    def apply_llm_decision(decision: RouteDecision, llm_result: dict[str, Any]) -> RouteDecision:
        category = str(llm_result.get("type") or "uncertain").strip().lower()
        primary = str(llm_result.get("primary_route") or category).strip().lower()
        confidence = float(llm_result.get("confidence") or 0.0)
        if category not in {"service", "product", "mixed", "uncertain"}:
            category = "uncertain"
        if primary not in {"service", "product"}:
            primary = decision.route

        if confidence >= 0.72 and category != "uncertain":
            decision.route = primary
            decision.category = category
            decision.confidence = round(confidence, 4)
            decision.source = "qwen_few_shot"
            decision.reason = str(llm_result.get("reason") or "千问结合问题与产品候选完成裁决")
            decision.needs_llm = False
        else:
            # 千问也不确定时保留本地结论，不允许随机翻转高置信结果。
            decision.source = "safe_fallback"
            decision.reason = "千问分类置信度不足，保留本地模型与检索证据结论"
            decision.needs_llm = False
        decision.details["llm_router"] = llm_result
        return decision


def compact_json(value: dict[str, Any]) -> str:
    """供日志和测试输出稳定、紧凑的中文 JSON。"""

    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
