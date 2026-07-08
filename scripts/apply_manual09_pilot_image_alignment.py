#!/usr/bin/env python3
"""
脚本说明：Manual09 英文手册图文对齐试点脚本，把人工确认的图片分配写回关系组，并把未绑定图片放入库存关系。

代码流程：
- 输入 Manual09 的人工图片分配 JSON。
- 写回已确认图片，并为剩余图片生成 suppressed 库存关系。
- 输出更新后的 Manual09 claim_relations.jsonl。
- 这是英文图片对齐试点，其他手册应使用通用脚本或复制后改 DOC。

说明：本文件已补充中文注释，重点解释数据流、关键规则和主入口；业务逻辑保持不变。
"""
from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

# 全局配置：DOC 是后续流程复用的常量。
DOC = "Manual09"
# 路径配置：BASE 指向本脚本读取或写入的关键目录/文件。
BASE = Path("processed/pilot_cleaning_v2/_english_split") / DOC
# 全局配置：ASSIGN 是后续流程复用的常量。
ASSIGN = BASE / "_pilot_image_assignments.json"
# 全局配置：INVENTORY_REL 是后续流程复用的常量。
INVENTORY_REL = f"{DOC}_rg_image_inventory_suppressed"
# 映射配置：LEGAL_PREFIXES 统一维护手册、图片或字段之间的对应关系。
LEGAL_PREFIXES = [DOC, "Boat"]


# 函数说明: 读取文件，并转换成后续处理需要的数据结构。
def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """说明：读取输入文件并转换为后续流程使用的数据结构。"""
    # 文件说明: 使用上下文管理器读写文件，确保资源及时关闭。
    with path.open("r", encoding="utf-8-sig") as handle:
        return [json.loads(line) for line in handle if line.strip()]


# 函数说明: 把处理结果写回文件，保持下游脚本可直接读取。
def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    """说明：把处理结果写入目标文件，保持下游脚本可直接读取。"""
    # 文件说明: 使用上下文管理器读写文件，确保资源及时关闭。
    with path.open("w", encoding="utf-8", newline="") as handle:
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


# 函数说明: 生成统一格式的引用、字典或输出行。
def make_ref(image_id: str, pic_index: int | None) -> dict[str, Any]:
    """说明：构造规范化记录或图片引用，避免各处手写字段不一致。"""
    return {
        "image_id": image_id,
        "pic_index": pic_index,
        "binding_status": "bound_verified",
        "confidence": "high",
        "evidence": "Manual09 pilot manual visual confirmation; official text not edited",
    }


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def inv_ref(image_id: str, pic_index: int | None) -> dict[str, Any]:
    """说明：处理 inv_ref 这一步的核心逻辑，供主流程或其他函数复用。"""
    return {
        "image_id": image_id,
        "pic_index": pic_index,
        "binding_status": "inventory_only_suppressed",
        "confidence": "medium",
        "evidence": "official image kept in knowledge base inventory; not used for answer unless separately confirmed",
    }


# 函数说明: 脚本主入口，负责参数解析和串联完整处理流程。
def main() -> None:
    """说明：命令行入口，负责解析参数并串联完整处理流程。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    raw = json.loads(ASSIGN.read_text(encoding="utf-8-sig"))
    assign = {k: v for k, v in raw.items() if not k.startswith("_")}

    relations = read_jsonl(BASE / "claim_relations.jsonl")
    catalog = read_jsonl(BASE / "official_image_catalog.jsonl")

    # 从当前所有图片引用中建立 image_id 到 pic_index 的映射。
    pic_index: dict[str, int | None] = {}
    for r in relations:
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for x in r.get("answer_image_refs") or []:
            iid = x.get("image_id")
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if iid and iid not in pic_index:
                pic_index[iid] = x.get("pic_index")

    # 读取每个 relation 的现有绑定图片，排除库存关系。
    existing: dict[str, list[str]] = {}
    for r in relations:
        rid = str(r.get("relation_group_id") or "")
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if rid == INVENTORY_REL:
            continue
        imgs = [x.get("image_id") for x in (r.get("answer_image_refs") or [])
                if x.get("image_id") and x.get("binding_status") != "inventory_only_suppressed"]
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if imgs:
            existing[rid] = imgs

    # 按目标 relation 收集新分配图片。
    new_by_rel: dict[str, list[str]] = {}
    inventory_keep: list[str] = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for iid, rec in assign.items():
        tgt = rec.get("target")
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if tgt == "INVENTORY":
            inventory_keep.append(iid)
        else:
            new_by_rel.setdefault(tgt, []).append(iid)

    # 校验目标 relation 是否存在。
    rel_ids = {str(r.get("relation_group_id") or "") for r in relations}
    missing_targets = [t for t in new_by_rel if t not in rel_ids]
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if missing_targets:
        raise SystemExit(f"ERROR target relations not found: {missing_targets}")

    # 应用绑定：合并旧图和新图，并按 pic_index 排序。
    changes = []
    touched = set(new_by_rel)
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for r in relations:
        rid = str(r.get("relation_group_id") or "")
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if rid not in touched:
            continue
        merged = list(dict.fromkeys((existing.get(rid, []) + new_by_rel[rid])))
        merged.sort(key=lambda i: (pic_index.get(i) if pic_index.get(i) is not None else 1e9, i))
        before = existing.get(rid, [])
        r["answer_image_refs"] = [make_ref(i, pic_index.get(i)) for i in merged]
        r["candidate_image_refs"] = []
        r["answer_include_images"] = True
        r["display_mode"] = "with_images"
        r["image_selection_policy"] = "manual_visual_confirmed_alignment"
        changes.append({"rel": rid, "before": before, "added": new_by_rel[rid], "after": merged})

    # --------------------------------------------------------------- 输入输出工具
    used = set()
    for r in relations:
        rid = str(r.get("relation_group_id") or "")
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if rid == INVENTORY_REL:
            continue
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for x in r.get("answer_image_refs") or []:
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if x.get("image_id"):
                used.add(x["image_id"])
    inv_imgs = sorted(set(inventory_keep), key=lambda i: (pic_index.get(i) if pic_index.get(i) is not None else 1e9, i))
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for r in relations:
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if str(r.get("relation_group_id") or "") == INVENTORY_REL:
            r["answer_image_refs"] = [inv_ref(i, pic_index.get(i)) for i in inv_imgs]
            break

    # 重建图片目录，记录 visual_label、状态和当前使用情况。
    labels = {iid: rec.get("label", "") for iid, rec in assign.items()}
    confirmed_n = 0
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for row in catalog:
        iid = row.get("image_id")
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if iid in labels and labels[iid]:
            row["visual_label"] = labels[iid]
            row["visual_status"] = "confirmed"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if str(row.get("visual_status")) == "confirmed":
            confirmed_n += 1
        row["currently_used_in_claim_or_relation"] = iid in used

    summary = {
        "doc": DOC,
        "official_total": len(catalog),
        "relations_touched": len(changes),
        "newly_bound_images": sum(len(v) for v in new_by_rel.values()),
        "inventory_kept": len(inv_imgs),
        "used_distinct": len(used),
        "catalog_confirmed": confirmed_n,
        "dry_run": args.dry_run,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("\nchanges (rel | +added -> after_count):")
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for c in changes:
        print(f"  {c['rel']} | +{c['added']} -> {len(c['after'])}")

    # 条件说明: 根据当前数据状态选择不同处理分支。
    if args.dry_run:
        return

    backup = BASE.parent / f"_manual09_pilot_image_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}" / DOC
    backup.mkdir(parents=True, exist_ok=True)
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for name in ("claim_relations.jsonl", "clean_official_claims.jsonl", "official_image_catalog.jsonl"):
        shutil.copy2(BASE / name, backup / name)
    write_jsonl(BASE / "claim_relations.jsonl", relations)
    write_jsonl(BASE / "official_image_catalog.jsonl", catalog)
    print(f"\n[ok] written. backup: {backup}")


# 主入口：直接运行本文件时从这里开始执行。
if __name__ == "__main__":
    main()
