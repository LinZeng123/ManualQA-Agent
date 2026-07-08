#!/usr/bin/env python3
"""
脚本说明：英文图片对齐通用试点脚本，将 pilot 图片分配结果写回指定英文手册。

代码流程：
- 输入指定英文手册的 pilot 图片分配 JSON。
- 合并旧绑定和新绑定，写回 relation 图片字段。
- 输出更新后的 claim_relations.jsonl。
- 只绑定 active relation，避免图片写到 suppressed 记录后检索不到。

说明：本文件已补充中文注释，重点解释数据流、关键规则和主入口；业务逻辑保持不变。
"""
from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any


# 全局配置：BASE_ROOT 是后续流程复用的常量。
BASE_ROOT = Path("processed/pilot_cleaning_v2/_english_split")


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


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def bound_ref(image_id: str, pic_index: int | None, evidence: str) -> dict[str, Any]:
    """说明：处理 bound_ref 这一步的核心逻辑，供主流程或其他函数复用。"""
    return {
        "image_id": image_id,
        "pic_index": pic_index,
        "binding_status": "bound_verified",
        "confidence": "high",
        "evidence": evidence,
    }


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def inventory_ref(image_id: str, pic_index: int | None) -> dict[str, Any]:
    """说明：处理 inventory_ref 这一步的核心逻辑，供主流程或其他函数复用。"""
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
    # 命令行参数只决定处理哪本手册、使用哪份人工分配表，以及是否只预览不写入。
    parser = argparse.ArgumentParser()
    parser.add_argument("--doc", required=True, help="Manual doc_id, e.g. Manual10")
    parser.add_argument("--assign", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    # 根据 doc_id 定位当前英文手册目录，并约定默认读取该目录下的人工图片分配文件。
    doc = args.doc
    base = BASE_ROOT / doc
    assign_path = args.assign or base / "_pilot_image_assignments.json"
    # 库存 relation 专门保存暂不用于答案的图片，避免图片丢失但也避免误出图。
    inventory_rel = f"{doc}_rg_image_inventory_suppressed"
    # evidence 会写入每个绑定图片引用，说明这批图是人工视觉确认后的结果。
    evidence = f"{doc} pilot image alignment: text-position evidence plus contact-sheet visual review; official text not edited"

    # assignments 是人工审核后的核心输入：每张图对应一个目标 relation、INVENTORY 或 KEEP_EXISTING。
    raw = json.loads(assign_path.read_text(encoding="utf-8-sig"))
    # 允许 JSON 里放 _ 开头的备注字段；真正执行时只处理图片 ID 键。
    assignments = {k: v for k, v in raw.items() if not k.startswith("_")}
    if not assignments:
        raise SystemExit(f"No assignments found in {assign_path}")

    # 读取当前知识库的 relation 和官方图片目录，后续所有写回都基于这两份文件。
    relations = read_jsonl(base / "claim_relations.jsonl")
    catalog = read_jsonl(base / "official_image_catalog.jsonl")
    # rel_ids 用来校验人工分配的目标 relation 是否真实存在，防止写入悬空 ID。
    rel_ids = {str(r.get("relation_group_id") or "") for r in relations}

    # pic_index 记录图片在官方文本中的 <PIC> 顺序，用于后面稳定排序。
    pic_index: dict[str, int | None] = {}
    # existing_by_image 记录图片当前所在的非库存 relation，主要用于审计旧绑定来源。
    existing_by_image: dict[str, str] = {}
    for relation in relations:
        rid = str(relation.get("relation_group_id") or "")
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for ref in relation.get("answer_image_refs") or []:
            iid = ref.get("image_id")
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if not iid:
                continue
            # setdefault 保留首次见到的 pic_index，避免后续重复引用覆盖原始顺序。
            pic_index.setdefault(iid, ref.get("pic_index"))
            if rid != inventory_rel and ref.get("binding_status") != "inventory_only_suppressed":
                existing_by_image.setdefault(iid, rid)

    # 人工分配表里的图片必须都存在于官方图片目录，避免拼错 ID 或引用不存在的图片。
    catalog_ids = {str(row.get("image_id") or "") for row in catalog}
    unknown_images = sorted(set(assignments) - catalog_ids)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if unknown_images:
        raise SystemExit(f"ERROR assignments include images not in catalog: {unknown_images[:20]}")

    # 将 assignments 拆成两个简单索引：图片 -> 目标 relation，图片 -> 人工视觉标签。
    target_by_image: dict[str, str] = {}
    labels: dict[str, str] = {}
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for image_id, rec in assignments.items():
        target = str(rec.get("target") or "").strip()
        # target 为空说明这张图没有明确去向，必须中止，避免悄悄漏图。
        if not target:
            raise SystemExit(f"ERROR missing target for {image_id}")
        # 目标只能是库存、保持原绑定，或者一个真实存在的 relation_group_id。
        if target not in {"INVENTORY", "KEEP_EXISTING"} and target not in rel_ids:
            raise SystemExit(f"ERROR target relation not found for {image_id}: {target}")
        target_by_image[image_id] = target
        # label 是人工看图后的文字说明，会同步写回 catalog 方便后续复核。
        labels[image_id] = str(rec.get("label") or "").strip()

    # 先建立“关系组 -> 图片列表”的新绑定表。
    # 对于人工重新分配的图片，必须从原 relation 移走，避免一张图同时出现在多个答案里。
    new_refs_by_rel: dict[str, list[str]] = {}
    # KEEP_EXISTING 表示沿用旧绑定；其他图片都属于可移动图片，需要重新计算归属。
    movable_images = {iid for iid, target in target_by_image.items() if target != "KEEP_EXISTING"}
    for relation in relations:
        # 库存 relation 只负责兜底保存未使用图片，不参与普通答案图片继承。
        rid = str(relation.get("relation_group_id") or "")
        if rid == inventory_rel:
            continue
        refs = []
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for ref in relation.get("answer_image_refs") or []:
            # 保留旧 relation 中没有被人工重新分配的有效图片。
            # inventory_only_suppressed 是库存图，不应该被当成答案图继承。
            iid = ref.get("image_id")
            if iid and ref.get("binding_status") != "inventory_only_suppressed" and iid not in movable_images:
                refs.append(iid)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if refs:
            # dict.fromkeys 用来保持原顺序去重，避免同一张图重复出现在一个 relation 中。
            new_refs_by_rel[rid] = list(dict.fromkeys(refs))

    # 再处理人工 assignments：INVENTORY 进入库存，其余图片追加到目标 relation。
    inventory_images: list[str] = []
    for image_id, target in target_by_image.items():
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if target == "KEEP_EXISTING":
            continue
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if target == "INVENTORY":
            inventory_images.append(image_id)
        else:
            new_refs_by_rel.setdefault(target, []).append(image_id)

    # 开始把新绑定表写回 relations，同时记录每个被改动的 relation，方便 dry-run 审计。
    touched: list[dict[str, Any]] = []
    for relation in relations:
        rid = str(relation.get("relation_group_id") or "")
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if rid == inventory_rel:
            continue
        # before/after 都只比较 image_id 列表，避免因 ref 结构字段顺序导致误判。
        before = [ref.get("image_id") for ref in relation.get("answer_image_refs") or [] if ref.get("image_id")]
        after = list(dict.fromkeys(new_refs_by_rel.get(rid, [])))
        # 图片按正文 <PIC> 顺序排序；没有 pic_index 的图片排到最后，再按 ID 稳定排序。
        after.sort(key=lambda iid: (pic_index.get(iid) if pic_index.get(iid) is not None else 10**9, iid))
        if before != after:
            # 只有图片列表发生变化时才写回，减少无意义文件差异。
            relation["answer_image_refs"] = [bound_ref(iid, pic_index.get(iid), evidence) for iid in after]
            relation["candidate_image_refs"] = []
            relation["answer_include_images"] = bool(after)
            relation["display_mode"] = "with_images" if after else "text_only"
            relation["image_selection_policy"] = "manual_visual_confirmed_alignment" if after else "text_only"
            touched.append({"relation_group_id": rid, "before": before, "after": after})

    # 库存图片也按原文位置排序，保证库存 relation 可审计、可复查。
    inv_sorted = sorted(set(inventory_images), key=lambda iid: (pic_index.get(iid) if pic_index.get(iid) is not None else 10**9, iid))
    for relation in relations:
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if str(relation.get("relation_group_id") or "") == inventory_rel:
            # 库存 relation 不参与答案出图，因此 display_mode 固定为 text_only。
            before = [ref.get("image_id") for ref in relation.get("answer_image_refs") or [] if ref.get("image_id")]
            relation["answer_image_refs"] = [inventory_ref(iid, pic_index.get(iid)) for iid in inv_sorted]
            relation["answer_include_images"] = False
            relation["display_mode"] = "text_only"
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if before != inv_sorted:
                touched.append({"relation_group_id": inventory_rel, "before": before, "after": inv_sorted})
            break

    # 统计当前真正被答案 relation 使用的图片，库存图片不算“已用于回答”。
    used = set()
    for relation in relations:
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if str(relation.get("relation_group_id") or "") == inventory_rel:
            continue
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for ref in relation.get("answer_image_refs") or []:
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if ref.get("image_id"):
                used.add(ref["image_id"])

    # 同步官方图片目录：写入人工视觉标签、确认状态和当前是否用于答案。
    confirmed = 0
    for row in catalog:
        iid = str(row.get("image_id") or "")
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if iid in labels:
            row["visual_label"] = labels[iid]
            row["visual_status"] = "confirmed" if labels[iid] else "needs_visual_review"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if row.get("visual_status") == "confirmed":
            confirmed += 1
        row["currently_used_in_claim_or_relation"] = iid in used

    # 汇总本次运行结果。dry-run 时只打印这些统计和 touched 列表，不写文件。
    summary = {
        "doc": doc,
        "assignments": len(assignments),
        "official_total": len(catalog),
        "used_distinct_non_inventory": len(used),
        "inventory_remaining": len(inv_sorted),
        "catalog_confirmed": confirmed,
        "relations_touched": len(touched),
        "dry_run": args.dry_run,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    # 只打印前 80 个改动，避免大手册一次输出过长。
    for change in touched[:80]:
        print(f"{change['relation_group_id']}: {len(change['before'])} -> {len(change['after'])}")
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if len(touched) > 80:
        print(f"... {len(touched) - 80} more touched relations")

    # dry-run 是安全预览模式，到这里直接返回，不产生任何文件写入。
    if args.dry_run:
        return

    # 正式写入前先备份两个会被覆盖的文件，方便发现问题后回滚。
    backup = BASE_ROOT / f"_pilot_image_alignment_backup_{doc}_{datetime.now().strftime('%Y%m%d_%H%M%S')}" / doc
    backup.mkdir(parents=True, exist_ok=True)
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for name in ("claim_relations.jsonl", "official_image_catalog.jsonl"):
        shutil.copy2(base / name, backup / name)
    # 最后写回 relation 图片绑定和官方图片目录。
    write_jsonl(base / "claim_relations.jsonl", relations)
    write_jsonl(base / "official_image_catalog.jsonl", catalog)
    print(f"[ok] written. backup: {backup}")


# 主入口：直接运行本文件时从这里开始执行。
if __name__ == "__main__":
    main()
