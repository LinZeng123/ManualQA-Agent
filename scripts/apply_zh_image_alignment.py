"""
脚本说明：中文手册图文对齐应用脚本，把人工确认的图片绑定写回 claim_relations。

代码流程：
- 输入中文手册人工确认图文对齐结果和官方插图目录。
- 按 relation 写回精准图片，并保留未绑定图片库存。
- 输出更新后的中文 claim_relations.jsonl。
- 宁可库存保留，也不要把无关图片绑定到答案 relation。

说明：本文件已补充中文注释，重点解释数据流、关键规则和主入口；业务逻辑保持不变。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any


# 路径配置：BASE 指向本脚本读取或写入的关键目录/文件。
BASE = Path("processed/pilot_cleaning_v2")
# 路径配置：OFFICIAL_IMAGE_DIR 指向本脚本读取或写入的关键目录/文件。
OFFICIAL_IMAGE_DIR = Path("知识库/赛事官方的知识库/插图")


# 全局配置：MANUALS 是后续流程复用的常量。
MANUALS = {
    "air_conditioner": {
        "manual_dir": "空调手册",
        "prefixes": ("Manual01", "air_conditioner"),
    },
    "chair": {
        "manual_dir": "人体工学椅手册",
        "prefixes": ("Manual02",),
    },
    "air_purifier": {
        "manual_dir": "空气净化器手册",
        "prefixes": ("Manual03",),
    },
    "blower": {
        "manual_dir": "吹风机手册",
        "prefixes": ("Manual04", "Blower"),
    },
    "steam_cleaner": {
        "manual_dir": "蒸汽清洁机手册",
        "prefixes": ("Manual05",),
    },
    "dishwasher": {
        "manual_dir": "洗碗机手册",
        "prefixes": ("Manual06", "Dish_washer"),
    },
    "drill": {
        "manual_dir": "电钻手册",
        "prefixes": ("drill0",),
    },
    "bike": {
        "manual_dir": "健身单车手册",
        "prefixes": ("Manual14", "exercise_bikes"),
    },
    "fitness_tracker": {
        "manual_dir": "健身追踪器手册",
        "prefixes": ("Manual16", "fitness_trackers"),
    },
    "fridge": {
        "manual_dir": "冰箱手册",
        "prefixes": ("Manual17", "fridge"),
    },
    "generator": {
        "manual_dir": "发电机手册",
        "prefixes": ("Manual18", "generator"),
    },
    "keyboard": {
        "manual_dir": "功能键盘手册",
        "prefixes": ("Manual21", "function_keyboard"),
    },
    "rideon_motorcycle": {
        "manual_dir": "儿童电动摩托车手册",
        "prefixes": ("Manual26", "rideon_motorcycle"),
    },
    "bluetooth_mouse": {
        "manual_dir": "蓝牙激光鼠标手册",
        "prefixes": ("Manual27",),
    },
    "oven": {
        "manual_dir": "烤箱手册",
        "prefixes": ("oven", "Manual28"),
    },
    "camera": {
        "manual_dir": "相机手册",
        "prefixes": ("Manual29", "Camera", "hybrid_instant_camera"),
    },
    "pump": {
        "manual_dir": "水泵手册",
        "prefixes": ("Manual31", "pump"),
    },
    "thermostat": {
        "manual_dir": "可编程温控器手册",
        "prefixes": ("Manual36", "thermostat"),
    },
    "vr": {
        "manual_dir": "VR头显手册",
        "prefixes": ("Manual38", "vr"),
    },
    "jetski": {
        "manual_dir": "摩托艇手册",
        "prefixes": ("Manual40", "jetski"),
    },
}


# 函数说明: 读取文件，并转换成后续处理需要的数据结构。
def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """说明：读取输入文件并转换为后续流程使用的数据结构。"""
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


# 函数说明: 把处理结果写回文件，保持下游脚本可直接读取。
def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    """说明：把处理结果写入目标文件，保持下游脚本可直接读取。"""
    # 文件说明: 使用上下文管理器读写文件，确保资源及时关闭。
    with path.open("w", encoding="utf-8", newline="") as handle:
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


# 函数说明: 处理图片 ID、图片引用或图文绑定关系。
def image_id_from_ref(ref: Any) -> str:
    """说明：提取或规范化图片引用，保证提交中的图片 ID 可追踪。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if isinstance(ref, str):
        return ref
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if isinstance(ref, dict):
        return str(ref.get("image_id") or ref.get("id") or "").strip()
    return ""


# 函数说明: 处理图片 ID、图片引用或图文绑定关系。
def official_images(prefixes: tuple[str, ...]) -> set[str]:
    """说明：扫描官方插图目录，得到当前手册可用的图片集合。"""
    out = set()
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for path in OFFICIAL_IMAGE_DIR.iterdir():
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not path.is_file():
            continue
        stem = path.stem
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if any(stem == prefix or stem.startswith(prefix + "_") for prefix in prefixes):
            out.add(stem)
    return out


# 函数说明: 提供稳定排序键，保证多次运行输出顺序一致。
def sort_key(image_id: str) -> tuple[str, int, str]:
    """说明：提供稳定排序键，确保输出文件顺序可复现。"""
    match = re.search(r"^(.*)_(\d+)$", image_id)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not match:
        return (image_id, 10**9, image_id)
    return (match.group(1), int(match.group(2)), image_id)


# 函数说明: 生成统一格式的引用、字典或输出行。
def make_ref(image_id: str, rec: dict[str, Any], manual_key: str) -> dict[str, Any]:
    """说明：构造规范化记录或图片引用，避免各处手写字段不一致。"""
    ref = {
        "image_id": image_id,
        "pic_index": rec.get("pic_index"),
        "binding_status": "bound_visual_verified",
        "confidence": rec.get("confidence", "high"),
        "evidence": f"zh image alignment {manual_key}: visual content reviewed against official <PIC> context; manual text unchanged",
    }
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if rec.get("label"):
        ref["visual_label"] = rec["label"]
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if rec.get("pic_context"):
        ref["pic_context"] = rec["pic_context"]
    return ref


# 函数说明: 生成统一格式的引用、字典或输出行。
def make_inventory_ref(image_id: str, rec: dict[str, Any], manual_key: str) -> dict[str, Any]:
    """说明：构造规范化记录或图片引用，避免各处手写字段不一致。"""
    ref = {
        "image_id": image_id,
        "pic_index": rec.get("pic_index"),
        "binding_status": "inventory_only_suppressed",
        "confidence": rec.get("confidence", "medium"),
        "evidence": f"zh image alignment {manual_key}: official image reviewed but no safe active answer relation exists; kept as suppressed inventory",
    }
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if rec.get("label"):
        ref["visual_label"] = rec["label"]
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if rec.get("pic_context"):
        ref["pic_context"] = rec["pic_context"]
    return ref


# 函数说明: 脚本主入口，负责参数解析和串联完整处理流程。
def main() -> None:
    """说明：命令行入口，负责解析参数并串联完整处理流程。"""
    parser = argparse.ArgumentParser(description="Apply visual-confirmed Chinese manual image alignment.")
    parser.add_argument("--manual", choices=sorted(MANUALS), required=True)
    parser.add_argument("--assign", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--allow-partial", action="store_true", help="Only move assigned images and preserve existing bindings for all others.")
    args = parser.parse_args()

    cfg = MANUALS[args.manual]
    manual_dir = BASE / cfg["manual_dir"]
    assign_path = args.assign or manual_dir / "_zh_image_assignments.json"
    raw = json.loads(assign_path.read_text(encoding="utf-8-sig"))
    assignments = {k: v for k, v in raw.items() if not k.startswith("_")}
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not assignments:
        raise SystemExit(f"No assignments in {assign_path}")

    official = official_images(tuple(cfg["prefixes"]))
    assigned = set(assignments)
    missing = sorted(official - assigned, key=sort_key)
    extra = sorted(assigned - official, key=sort_key)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if (missing and not args.allow_partial) or extra:
        raise SystemExit(
            "Assignment coverage is not exact.\n"
            f"missing({len(missing)}): {missing[:30]}\n"
            f"extra({len(extra)}): {extra[:30]}"
        )

    relations = read_jsonl(manual_dir / "claim_relations.jsonl")
    rel_by_id = {str(row.get("relation_group_id") or ""): row for row in relations}
    bad_targets = sorted(
        {
            str(rec.get("target") or "").strip()
            for rec in assignments.values()
            if str(rec.get("target") or "").strip() not in rel_by_id and str(rec.get("target") or "").strip() != "INVENTORY"
        }
    )
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if bad_targets:
        raise SystemExit(f"Unknown relation target(s): {bad_targets[:30]}")

    before_used = set()
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for rel in relations:
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for ref in rel.get("answer_image_refs") or []:
            image_id = image_id_from_ref(ref)
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if image_id in official:
                before_used.add(image_id)

    refs_by_rel: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    inventory_pairs: list[tuple[str, dict[str, Any]]] = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for image_id, rec in assignments.items():
        target = str(rec.get("target") or "").strip()
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if target == "INVENTORY":
            inventory_pairs.append((image_id, rec))
        else:
            refs_by_rel.setdefault(target, []).append((image_id, rec))

    # 条件说明: 根据当前数据状态选择不同处理分支。
    if inventory_pairs:
        inventory_id = f"{next(iter(rel_by_id)).split('_rg_')[0]}_rg_image_inventory_suppressed"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if inventory_id not in rel_by_id:
            inventory_relation = {
                "type": "image_inventory",
                "group": "官方图片库存（不直接出图）",
                "parent_chunk_id": relations[0].get("parent_chunk_id"),
                "claim_ids": list(relations[0].get("claim_ids") or [])[:1],
                "lead_claim_id": (list(relations[0].get("claim_ids") or [])[:1] or [relations[0].get("lead_claim_id")])[0],
                "relation_strength": "weak",
                "relation_confidence": "medium",
                "human_verified": True,
                "rule_verified": False,
                "evidence": "official images retained after visual review; suppressed to avoid unrelated answer images",
                "display_mode": "text_only",
                "answer_image_refs": [],
                "answer_include_images": False,
                "image_selection_policy": "inventory_only_suppressed",
                "source_group": "官方图片库存",
                "relation_group_id": inventory_id,
                "group_title": "官方图片库存（不直接出图）",
                "topic_group_id": f"{next(iter(rel_by_id)).split('_rg_')[0]}_topic_image_inventory",
                "topic_group": "官方图片库存",
                "answer_scope": "text_only",
                "relation_origin": "zh_image_alignment_inventory",
                "subtopic_group": "官方图片库存",
                "source_parent_chunk_id": relations[0].get("source_parent_chunk_id") or relations[0].get("parent_chunk_id"),
                "source_parent_chunk_ids": relations[0].get("source_parent_chunk_ids") or [relations[0].get("parent_chunk_id")],
                "parent_chunk_ids": relations[0].get("parent_chunk_ids") or [relations[0].get("parent_chunk_id")],
                "retrieval_suppressed": True,
            }
            relations.append(inventory_relation)
            rel_by_id[inventory_id] = inventory_relation
        refs_by_rel[inventory_id] = inventory_pairs

    touched = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for rel in relations:
        rid = str(rel.get("relation_group_id") or "")
        old_refs = rel.get("answer_image_refs") or []
        kept = [ref for ref in old_refs if image_id_from_ref(ref) not in assigned]
        new_pairs = sorted(refs_by_rel.get(rid, []), key=lambda item: (item[1].get("pic_index") if item[1].get("pic_index") is not None else 10**9, sort_key(item[0])))
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if rid.endswith("_rg_image_inventory_suppressed"):
            new_refs = kept + [make_inventory_ref(image_id, rec, args.manual) for image_id, rec in new_pairs]
        else:
            new_refs = kept + [make_ref(image_id, rec, args.manual) for image_id, rec in new_pairs]
        old_ids = [image_id_from_ref(ref) for ref in old_refs if image_id_from_ref(ref)]
        new_ids = [image_id_from_ref(ref) for ref in new_refs if image_id_from_ref(ref)]
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if old_ids != new_ids:
            rel["answer_image_refs"] = new_refs
            rel["candidate_image_refs"] = []
            is_inventory = rid.endswith("_rg_image_inventory_suppressed")
            rel["answer_include_images"] = bool(new_refs) and not is_inventory
            rel["display_mode"] = "text_only" if is_inventory or not new_refs else "with_images"
            rel["image_selection_policy"] = "inventory_only_suppressed" if is_inventory else ("manual_visual_confirmed_alignment" if new_refs else "text_only")
            touched.append({"relation_group_id": rid, "before": old_ids, "after": new_ids})

    after_used = set()
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for rel in relations:
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for ref in rel.get("answer_image_refs") or []:
            image_id = image_id_from_ref(ref)
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if image_id in official:
                after_used.add(image_id)

    summary = {
        "manual": cfg["manual_dir"],
        "assignments": len(assignments),
        "official_images": len(official),
        "before_bound_official": len(before_used),
        "after_bound_official": len(after_used),
        "missing_after": len(official - after_used),
        "relations_touched": len(touched),
        "dry_run": args.dry_run,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for item in touched[:100]:
        print(f"{item['relation_group_id']}: {len(item['before'])} -> {len(item['after'])}")
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if len(touched) > 100:
        print(f"... {len(touched) - 100} more")

    # 条件说明: 根据当前数据状态选择不同处理分支。
    if args.dry_run:
        return

    backup = BASE / f"_zh_image_alignment_backup_{args.manual}_{datetime.now().strftime('%Y%m%d_%H%M%S')}" / cfg["manual_dir"]
    backup.mkdir(parents=True, exist_ok=True)
    shutil.copy2(manual_dir / "claim_relations.jsonl", backup / "claim_relations.jsonl")
    write_jsonl(manual_dir / "claim_relations.jsonl", relations)
    print(f"[ok] written: {manual_dir / 'claim_relations.jsonl'}")
    print(f"[ok] backup: {backup}")


# 主入口：直接运行本文件时从这里开始执行。
if __name__ == "__main__":
    main()
