#!/usr/bin/env python3
"""
脚本说明：统一索引构建脚本，把父块、关系组、claim 和图片统一转换为检索记录。

代码流程：
- 输入每本手册的父块、关系组和 claim 三层 JSONL。
- 把三层结构和图片库存统一转成可检索 record。
- 输出 processed/pilot_cleaning_v2/_unified_index/unified_index.jsonl。
- link_issues 必须为 0，否则回答阶段可能断链或丢图。

说明：本文件已补充中文注释，重点解释数据流、关键规则和主入口；业务逻辑保持不变。
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


# 路径配置：BASE_DIR 指向本脚本读取或写入的关键目录/文件。
BASE_DIR = Path("processed/pilot_cleaning_v2")
# 路径配置：ENGLISH_DIR 指向本脚本读取或写入的关键目录/文件。
ENGLISH_DIR = BASE_DIR / "_english_split"
# 路径配置：OUT_DIR 指向本脚本读取或写入的关键目录/文件。
OUT_DIR = BASE_DIR / "_unified_index"
# 全局配置：TRI_LAYER_FILES 是后续流程复用的常量。
TRI_LAYER_FILES = (
    "clean_parent_chunks.jsonl",
    "clean_official_claims.jsonl",
    "claim_relations.jsonl",
)
# 全局配置：OLD_AGGREGATE_MANUAL_DIRS 是后续流程复用的常量。
OLD_AGGREGATE_MANUAL_DIRS = {
    "\u6c47\u603b\u82f1\u6587\u624b\u518c",
}

# 映射配置：ENGLISH_PRODUCT_OVERRIDES 统一维护手册、图片或字段之间的对应关系。
ENGLISH_PRODUCT_OVERRIDES = {
    "Manual09": "2021 Yamaha 210FSH Sport / Deluxe Boat",
    "Manual10": "Digital Camera",
    "Manual20": "2005 Yamaha WaveRunner / Personal Watercraft",
    "Manual33": "Network Security Camera",
    "Manual35": "Color Television",
}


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


# 函数说明: 把处理结果写回文件，保持下游脚本可直接读取。
def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    """说明：把处理结果写入目标文件，保持下游脚本可直接读取。"""
    # 文件说明: 使用上下文管理器读写文件，确保资源及时关闭。
    with path.open("w", encoding="utf-8", newline="") as handle:
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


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
    return " ".join(str(value).replace("\r", "\n").split())


# 函数说明: 清理文本噪声，避免影响检索、回答或提交格式。
def clean_list(values: Any) -> list[str]:
    """说明：清洗文本中的噪声格式，避免影响检索或提交格式。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not values:
        return []
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if isinstance(values, str):
        return [values] if values else []
    result: list[str] = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for value in values:
        text = compact(value)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if text and text not in result:
            result.append(text)
    return result


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def safe_id(text: str) -> str:
    """说明：处理 safe_id 这一步的核心逻辑，供主流程或其他函数复用。"""
    text = text.strip()
    text = re.sub(r"[^0-9A-Za-z_\-\u4e00-\u9fff]+", "_", text)
    text = re.sub(r"_+", "_", text).strip("_")
    return text[:80] or "untitled"


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def has_layers(path: Path) -> bool:
    """说明：处理 has_layers 这一步的核心逻辑，供主流程或其他函数复用。"""
    return path.is_dir() and all((path / name).exists() for name in TRI_LAYER_FILES)


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def iter_manual_dirs(base_dir: Path, english_dir: Path) -> list[tuple[Path, str]]:
    """说明：处理 iter_manual_dirs 这一步的核心逻辑，供主流程或其他函数复用。"""
    dirs: list[tuple[Path, str]] = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for path in sorted(base_dir.iterdir(), key=lambda item: item.name):
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if path.name.startswith("_") or path.name in OLD_AGGREGATE_MANUAL_DIRS or not has_layers(path):
            continue
        dirs.append((path, "zh"))
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if english_dir.exists():
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for path in sorted(english_dir.iterdir(), key=lambda item: item.name):
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if path.name.startswith("_") or not has_layers(path):
                continue
            dirs.append((path, "en"))
    return dirs


# 函数说明: 加载配置、缓存或知识库数据，并做基础校验。
def load_english_profiles(english_dir: Path) -> dict[str, dict[str, str]]:
    """说明：加载配置或数据文件，并做必要的默认值处理。"""
    path = english_dir / "_product_profiles.csv"
    profiles: dict[str, dict[str, str]] = {}
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not path.exists():
        return profiles
    # 文件说明: 使用上下文管理器读写文件，确保资源及时关闭。
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for row in csv.DictReader(handle):
            doc_id = compact(row.get("doc_id"))
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if doc_id:
                profiles[doc_id] = {key: compact(value) for key, value in row.items()}
    return profiles


# 函数说明: 处理 relation 关系组的 claim、parent 和图片引用。
def relation_claim_ids(relation: dict[str, Any]) -> list[str]:
    """说明：处理 relation 关系组的 claim、parent、图片等结构字段。"""
    claim_ids: list[str] = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for key in ("claim_ids", "to"):
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for claim_id in relation.get(key) or []:
            text = compact(claim_id)
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if text and text not in claim_ids:
                claim_ids.append(text)
    from_id = compact(relation.get("from"))
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if from_id and from_id not in claim_ids:
        claim_ids.append(from_id)
    return claim_ids


# 函数说明: 处理 relation 关系组的 claim、parent 和图片引用。
def relation_parent_ids(relation: dict[str, Any]) -> list[str]:
    """说明：处理 relation 关系组的 claim、parent、图片等结构字段。"""
    ids = clean_list(relation.get("parent_chunk_ids"))
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not ids and relation.get("parent_chunk_id"):
        ids = [compact(relation.get("parent_chunk_id"))]
    return ids


# 函数说明: 处理图片 ID、图片引用或图文绑定关系。
def image_ids(image_refs: Any) -> list[str]:
    """说明：提取或规范化图片引用，保证提交中的图片 ID 可追踪。"""
    ids: list[str] = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for image in image_refs or []:
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not isinstance(image, dict):
            continue
        binding = compact(image.get("binding_status")).lower()
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if binding.startswith("rejected") or binding.startswith("skip"):
            continue
        image_id = compact(image.get("image_id"))
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if image_id and image_id not in ids:
            ids.append(image_id)
    return ids


# 函数说明: 合并多个来源的数据，同时保持顺序稳定和去重。
def merge_image_refs(relations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """说明：合并多处来源的数据并做去重处理。"""
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for relation in relations:
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for image in relation.get("answer_image_refs") or []:
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if not isinstance(image, dict):
                continue
            key = compact(image.get("image_id")) or json.dumps(image, ensure_ascii=False, sort_keys=True)
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if key and key not in seen:
                seen.add(key)
                merged.append(image)
    return merged


# 函数说明: 从候选值中选出最适合写入记录的结果。
def pick_doc_id(rows: list[dict[str, Any]], fallback: str) -> str:
    """说明：在多个候选值里选择最可靠的一个作为最终字段。"""
    counts = Counter(compact(row.get("doc_id")) for row in rows if row.get("doc_id"))
    return counts.most_common(1)[0][0] if counts else fallback


# 函数说明: 处理产品名、手册归属或路由相关逻辑。
def product_info(
    manual_dir: Path,
    language_hint: str,
    parents: list[dict[str, Any]],
    claims: list[dict[str, Any]],
    profiles: dict[str, dict[str, str]],
) -> dict[str, str]:
    """说明：根据题目或元数据判断产品名称和手册归属。"""
    doc_id = pick_doc_id(claims or parents, manual_dir.name)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if language_hint == "en":
        profile_name = compact(profiles.get(doc_id, {}).get("name_guess"))
        product = ENGLISH_PRODUCT_OVERRIDES.get(doc_id) or profile_name or doc_id
        manual_name = product
    else:
        source_product = compact((claims[0] if claims else parents[0]).get("product")) if (claims or parents) else ""
        product = source_product or manual_dir.name
        manual_name = manual_dir.name
    return {
        "doc_id": doc_id,
        "product": product,
        "product_code": doc_id,
        "manual_name": manual_name,
        "language": language_hint,
        "manual_dir": str(manual_dir),
    }


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def source_from(row: dict[str, Any], manual_dir: Path) -> dict[str, Any]:
    """说明：处理 source_from 这一步的核心逻辑，供主流程或其他函数复用。"""
    return {
        "manual_dir": str(manual_dir),
        "source_pdf": row.get("source_pdf"),
        "target_official_txt": row.get("target_official_txt"),
        "source_grade": row.get("source_grade"),
        "page_start": row.get("page_start"),
        "page_end": row.get("page_end"),
        "official_text_span": row.get("official_text_span"),
        "source_parent_chunk_ids": row.get("source_parent_chunk_ids") or row.get("source_parent_chunk_id"),
        "source_sections": row.get("source_sections"),
    }


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def common_fields(info: dict[str, str], record_type: str, record_id: str) -> dict[str, Any]:
    """说明：处理 common_fields 这一步的核心逻辑，供主流程或其他函数复用。"""
    return {
        "record_id": record_id,
        "record_type": record_type,
        "product": info["product"],
        "doc_id": info["doc_id"],
        "manual_name": info["manual_name"],
        "product_code": info["product_code"],
        "language": info["language"],
    }


# 函数说明: 根据上游输入构建下游需要的结构化记录。
def build_parent_record(
    parent: dict[str, Any],
    info: dict[str, str],
    manual_dir: Path,
) -> dict[str, Any]:
    """说明：把上游原始数据转换为下游需要的结构化结果。"""
    parent_id = compact(parent.get("parent_chunk_id"))
    record = common_fields(info, "parent_record", f"parent:{parent_id}")
    record.update(
        {
            "parent_chunk_id": parent_id,
            "relation_group_id": "",
            "relation_group_ids": clean_list(parent.get("relation_group_ids")),
            "topic_group": compact(parent.get("topic_groups") or parent.get("section")),
            "topic_group_id": compact(parent.get("topic_group_ids")),
            "group_title": compact(parent.get("section")),
            "retrieval_text": compact(parent.get("retrieval_text") or parent.get("clean_text")),
            "claim_text": compact(parent.get("clean_text")),
            "claim_ids": clean_list(parent.get("child_claim_ids")),
            "answer_scope": "parent_scope",
            "answer_image_refs": [],
            "image_ids": [],
            "confidence": compact(parent.get("confidence")),
            "source": source_from(parent, manual_dir),
        }
    )
    return record


# 函数说明: 根据上游输入构建下游需要的结构化记录。
def build_relation_record(
    relation: dict[str, Any],
    claims_by_id: dict[str, dict[str, Any]],
    info: dict[str, str],
    manual_dir: Path,
) -> dict[str, Any]:
    """说明：把上游原始数据转换为下游需要的结构化结果。"""
    relation_id = compact(relation.get("relation_group_id"))
    claim_ids = relation_claim_ids(relation)
    claims = [claims_by_id[claim_id] for claim_id in claim_ids if claim_id in claims_by_id]
    claim_text = "\n".join(compact(claim.get("clean_text")) for claim in claims if claim.get("clean_text"))
    title = compact(relation.get("group_title") or relation.get("group") or relation.get("source_group"))
    topic = compact(relation.get("topic_group") or relation.get("subtopic_group"))
    retrieval_parts = [
        info["product"],
        topic,
        title,
        compact(relation.get("retrieval_text")),
        claim_text,
    ]
    record = common_fields(info, "relation_record", f"relation:{relation_id}")
    refs = relation.get("answer_image_refs") or []
    record.update(
        {
            "parent_chunk_id": compact(relation.get("parent_chunk_id")),
            "parent_chunk_ids": relation_parent_ids(relation),
            "relation_group_id": relation_id,
            "relation_group_ids": [relation_id] if relation_id else [],
            "topic_group": topic,
            "topic_group_id": compact(relation.get("topic_group_id")),
            "group_title": title,
            "retrieval_text": compact(" ".join(part for part in retrieval_parts if part)),
            "claim_text": compact(claim_text),
            "claim_ids": claim_ids,
            "answer_scope": compact(relation.get("answer_scope") or "expand_to_relation_group"),
            "answer_image_refs": refs,
            "image_ids": image_ids(refs),
            "answer_include_images": bool(relation.get("answer_include_images")),
            "display_mode": compact(relation.get("display_mode")),
            "confidence": compact(relation.get("relation_confidence") or relation.get("confidence")),
            "source": source_from(relation, manual_dir),
        }
    )
    return record


# 函数说明: 根据上游输入构建下游需要的结构化记录。
def build_claim_record(
    claim: dict[str, Any],
    claim_to_relations: dict[str, list[str]],
    info: dict[str, str],
    manual_dir: Path,
) -> dict[str, Any]:
    """说明：把上游原始数据转换为下游需要的结构化结果。"""
    claim_id = compact(claim.get("claim_id"))
    relation_ids = claim_to_relations.get(claim_id, [])
    record = common_fields(info, "claim_record", f"claim:{claim_id}")
    record.update(
        {
            "parent_chunk_id": compact(claim.get("parent_chunk_id")),
            "relation_group_id": relation_ids[0] if relation_ids else "",
            "relation_group_ids": relation_ids,
            "topic_group": "",
            "topic_group_id": "",
            "group_title": compact(claim.get("chunk_type") or claim.get("chunk_type_en")),
            "retrieval_text": compact(claim.get("retrieval_text") or claim.get("clean_text")),
            "claim_text": compact(claim.get("clean_text")),
            "claim_ids": [claim_id] if claim_id else [],
            "answer_scope": "claim_precise",
            "answer_image_refs": [],
            "image_ids": [],
            "confidence": compact(claim.get("confidence")),
            "source": source_from(claim, manual_dir),
        }
    )
    return record


# 函数说明: 根据上游输入构建下游需要的结构化记录。
def build_image_records(info: dict[str, str], manual_dir: Path) -> list[dict[str, Any]]:
    """说明：把上游原始数据转换为下游需要的结构化结果。"""
    catalog_path = manual_dir / "official_image_catalog.jsonl"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not catalog_path.exists():
        return []

    records: list[dict[str, Any]] = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for image in read_jsonl(catalog_path):
        image_id = compact(image.get("image_id"))
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not image_id:
            continue
        label = compact(image.get("visual_label"))
        status = compact(image.get("alignment_status") or image.get("status"))
        notes = compact(image.get("notes"))
        retrieval_text = compact(
            " ".join(
                part
                for part in [
                    info["product"],
                    image_id,
                    label,
                    status,
                    notes,
                    compact(image.get("source_filename")),
                ]
                if part
            )
        )
        record = common_fields(info, "image_record", f"image:{info['doc_id']}:{image_id}")
        record.update(
            {
                "parent_chunk_id": "",
                "parent_chunk_ids": [],
                "relation_group_id": compact(image.get("relation_group_id")),
                "relation_group_ids": clean_list(image.get("relation_group_ids")),
                "topic_group": compact(image.get("topic_group")),
                "topic_group_id": "",
                "group_title": label or image_id,
                "retrieval_text": retrieval_text,
                "claim_text": label,
                "claim_ids": clean_list(image.get("claim_ids")),
                "answer_scope": "image_inventory",
                "answer_image_refs": [
                    {
                        "image_id": image_id,
                        "binding_status": status or "catalog_only",
                        "reason": label or notes,
                    }
                ],
                "image_ids": [image_id],
                "image_id": image_id,
                "image_path": compact(image.get("image_path")),
                "source_filename": compact(image.get("source_filename")),
                "visual_label": label,
                "alignment_status": status or "catalog_only",
                "currently_used": bool(image.get("currently_used")),
                "confidence": compact(image.get("confidence")),
                "source": {
                    "manual_dir": str(manual_dir),
                    "catalog_path": str(catalog_path),
                    "source_filename": image.get("source_filename"),
                },
            }
        )
        records.append(record)
    return records


# 函数说明: 根据上游输入构建下游需要的结构化记录。
def build_topic_records(
    relations: list[dict[str, Any]],
    claims_by_id: dict[str, dict[str, Any]],
    info: dict[str, str],
    manual_dir: Path,
) -> list[dict[str, Any]]:
    """说明：把上游原始数据转换为下游需要的结构化结果。"""
    topic_groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for relation in relations:
        topic_id = compact(relation.get("topic_group_id"))
        topic = compact(relation.get("topic_group") or relation.get("subtopic_group") or "General")
        topic_groups[(topic_id, topic)].append(relation)

    records: list[dict[str, Any]] = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for index, ((topic_id, topic), topic_relations) in enumerate(topic_groups.items(), start=1):
        relation_ids = [compact(item.get("relation_group_id")) for item in topic_relations if item.get("relation_group_id")]
        claim_ids: list[str] = []
        parent_ids: list[str] = []
        titles: list[str] = []
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for relation in topic_relations:
            title = compact(relation.get("group_title") or relation.get("group"))
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if title and title not in titles:
                titles.append(title)
            # 循环说明: 遍历当前集合，对每个元素执行相同处理。
            for claim_id in relation_claim_ids(relation):
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if claim_id not in claim_ids:
                    claim_ids.append(claim_id)
            # 循环说明: 遍历当前集合，对每个元素执行相同处理。
            for parent_id in relation_parent_ids(relation):
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if parent_id not in parent_ids:
                    parent_ids.append(parent_id)
        sample_claims = [
            compact(claims_by_id[claim_id].get("clean_text"))
            for claim_id in claim_ids[:8]
            if claim_id in claims_by_id
        ]
        refs = merge_image_refs(topic_relations)
        rid = topic_id or f"{info['doc_id']}_topic_{index:03d}_{safe_id(topic)}"
        record = common_fields(info, "topic_record", f"topic:{rid}")
        record.update(
            {
                "parent_chunk_id": parent_ids[0] if parent_ids else "",
                "parent_chunk_ids": parent_ids,
                "relation_group_id": relation_ids[0] if relation_ids else "",
                "relation_group_ids": relation_ids,
                "topic_group": topic,
                "topic_group_id": topic_id,
                "group_title": topic,
                "retrieval_text": compact(" ".join([info["product"], topic, " ".join(titles[:12]), " ".join(sample_claims)])),
                "claim_text": compact("\n".join(sample_claims)),
                "claim_ids": claim_ids,
                "answer_scope": "topic_expand",
                "answer_image_refs": refs,
                "image_ids": image_ids(refs),
                "confidence": "",
                "source": {
                    "manual_dir": str(manual_dir),
                    "relation_count": len(topic_relations),
                    "claim_count": len(claim_ids),
                },
            }
        )
        records.append(record)
    return records


# 函数说明: 根据上游输入构建下游需要的结构化记录。
def build_records_for_manual(
    manual_dir: Path,
    language_hint: str,
    profiles: dict[str, dict[str, str]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """说明：把上游原始数据转换为下游需要的结构化结果。"""
    parents = read_jsonl(manual_dir / "clean_parent_chunks.jsonl")
    claims = read_jsonl(manual_dir / "clean_official_claims.jsonl")
    relations_all = read_jsonl(manual_dir / "claim_relations.jsonl")
    relations = [relation for relation in relations_all if not relation.get("retrieval_suppressed")]
    info = product_info(manual_dir, language_hint, parents, claims, profiles)

    parents_by_id = {compact(parent.get("parent_chunk_id")): parent for parent in parents if parent.get("parent_chunk_id")}
    claims_by_id = {compact(claim.get("claim_id")): claim for claim in claims if claim.get("claim_id")}
    claim_to_relations: dict[str, list[str]] = defaultdict(list)
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for relation in relations:
        relation_id = compact(relation.get("relation_group_id"))
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for claim_id in relation_claim_ids(relation):
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if relation_id and relation_id not in claim_to_relations[claim_id]:
                claim_to_relations[claim_id].append(relation_id)

    records: list[dict[str, Any]] = []
    records.extend(build_topic_records(relations, claims_by_id, info, manual_dir))
    records.extend(build_parent_record(parent, info, manual_dir) for parent in parents)
    records.extend(build_relation_record(relation, claims_by_id, info, manual_dir) for relation in relations)
    records.extend(build_claim_record(claim, claim_to_relations, info, manual_dir) for claim in claims)
    records.extend(build_image_records(info, manual_dir))

    relation_missing_claims = 0
    relation_missing_parents = 0
    parent_missing_claims = 0
    claim_missing_parent = 0
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for relation in relations:
        relation_missing_claims += sum(1 for claim_id in relation_claim_ids(relation) if claim_id not in claims_by_id)
        parent_ids = relation_parent_ids(relation)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if parent_ids:
            relation_missing_parents += sum(1 for parent_id in parent_ids if parent_id not in parents_by_id)
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for parent in parents:
        parent_missing_claims += sum(1 for claim_id in clean_list(parent.get("child_claim_ids")) if claim_id not in claims_by_id)
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for claim in claims:
        parent_id = compact(claim.get("parent_chunk_id"))
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if parent_id and parent_id not in parents_by_id:
            claim_missing_parent += 1

    stats = {
        "doc_id": info["doc_id"],
        "product": info["product"],
        "manual_name": info["manual_name"],
        "language": info["language"],
        "parents": len(parents),
        "relations": len(relations),
        "claims": len(claims),
        "topics": sum(1 for record in records if record["record_type"] == "topic_record"),
        "records": len(records),
        "relation_missing_claims": relation_missing_claims,
        "relation_missing_parents": relation_missing_parents,
        "parent_missing_claims": parent_missing_claims,
        "claim_missing_parent": claim_missing_parent,
        "relation_image_refs": sum(len(relation.get("answer_image_refs") or []) for relation in relations),
        "image_records": sum(1 for record in records if record["record_type"] == "image_record"),
    }
    return records, stats


# 函数说明: 把处理结果写回文件，保持下游脚本可直接读取。
def write_summary(path: Path, rows: list[dict[str, Any]]) -> None:
    """说明：把处理结果写入目标文件，保持下游脚本可直接读取。"""
    headers = [
        "doc_id",
        "product",
        "manual_name",
        "language",
        "parents",
        "relations",
        "claims",
        "topics",
        "records",
        "relation_missing_claims",
        "relation_missing_parents",
        "parent_missing_claims",
        "claim_missing_parent",
        "relation_image_refs",
        "image_records",
    ]
    # 文件说明: 使用上下文管理器读写文件，确保资源及时关闭。
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)


# 函数说明: 脚本主入口，负责参数解析和串联完整处理流程。
def main() -> None:
    """说明：命令行入口，负责解析参数并串联完整处理流程。"""
    parser = argparse.ArgumentParser(description="Build unified four-level retrieval index.")
    parser.add_argument("--base-dir", type=Path, default=BASE_DIR)
    parser.add_argument("--english-dir", type=Path, default=ENGLISH_DIR)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    parser.add_argument("--language", choices=["all", "zh", "en"], default="all")
    args = parser.parse_args()

    profiles = load_english_profiles(args.english_dir)
    manual_dirs = iter_manual_dirs(args.base_dir, args.english_dir)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if args.language != "all":
        manual_dirs = [item for item in manual_dirs if item[1] == args.language]

    all_records: list[dict[str, Any]] = []
    summary_rows: list[dict[str, Any]] = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for manual_dir, language_hint in manual_dirs:
        records, stats = build_records_for_manual(manual_dir, language_hint, profiles)
        all_records.extend(records)
        summary_rows.append(stats)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(args.out_dir / "unified_index.jsonl", all_records)
    write_summary(args.out_dir / "unified_index_summary.csv", summary_rows)

    record_type_counts = Counter(record["record_type"] for record in all_records)
    language_counts = Counter(record["language"] for record in all_records)
    link_issues = {
        "relation_missing_claims": sum(row["relation_missing_claims"] for row in summary_rows),
        "relation_missing_parents": sum(row["relation_missing_parents"] for row in summary_rows),
        "parent_missing_claims": sum(row["parent_missing_claims"] for row in summary_rows),
        "claim_missing_parent": sum(row["claim_missing_parent"] for row in summary_rows),
    }
    stats = {
        "manuals": len(summary_rows),
        "records": len(all_records),
        "record_type_counts": dict(record_type_counts),
        "language_counts": dict(language_counts),
        "link_issues": link_issues,
        "summary_csv": str(args.out_dir / "unified_index_summary.csv"),
        "index_jsonl": str(args.out_dir / "unified_index.jsonl"),
    }
    (args.out_dir / "unified_index_stats.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(stats, ensure_ascii=False, indent=2))


# 主入口：直接运行本文件时从这里开始执行。
if __name__ == "__main__":
    main()
