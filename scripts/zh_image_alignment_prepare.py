"""
脚本说明：中文手册图文对齐准备脚本，导出 PIC 上下文、候选关系和图片联系表供人工审核。

代码流程：
- 输入中文官方 txt、插图目录和现有三层知识库。
- 抽取每个 <PIC> 的上下文、候选 relation 和联系表。
- 输出人工审核用 CSV 与图片 contact sheet。
- 该脚本只准备审计材料，不直接修改知识库。

说明：本文件已补充中文注释，重点解释数据流、关键规则和主入口；业务逻辑保持不变。
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


# 路径配置：BASE 指向本脚本读取或写入的关键目录/文件。
BASE = Path("processed/pilot_cleaning_v2")
# 全局配置：OFFICIAL 是后续流程复用的常量。
OFFICIAL = Path("知识库/赛事官方的知识库")
# 路径配置：IMAGE_DIR 指向本脚本读取或写入的关键目录/文件。
IMAGE_DIR = OFFICIAL / "插图"
# 全局配置：OUT_ROOT 是后续流程复用的常量。
OUT_ROOT = BASE / "_zh_image_alignment_review"


# 全局配置：MANUALS 是后续流程复用的常量。
MANUALS = {
    "air_conditioner": {
        "manual_dir": "空调手册",
        "txt": "空调手册.txt",
        "prefixes": ("Manual01", "air_conditioner"),
    },
    "chair": {
        "manual_dir": "人体工学椅手册",
        "txt": "人体工学椅手册.txt",
        "prefixes": ("Manual02",),
    },
    "air_purifier": {
        "manual_dir": "空气净化器手册",
        "txt": "空气净化器手册.txt",
        "prefixes": ("Manual03",),
    },
    "blower": {
        "manual_dir": "吹风机手册",
        "txt": "吹风机手册.txt",
        "prefixes": ("Manual04", "Blower"),
    },
    "steam_cleaner": {
        "manual_dir": "蒸汽清洁机手册",
        "txt": "蒸汽清洁机手册.txt",
        "prefixes": ("Manual05",),
    },
    "dishwasher": {
        "manual_dir": "洗碗机手册",
        "txt": "洗碗机手册.txt",
        "prefixes": ("Manual06", "Dish_washer"),
    },
    "drill": {
        "manual_dir": "电钻手册",
        "txt": "电钻手册.txt",
        "prefixes": ("drill0",),
    },
    "bike": {
        "manual_dir": "健身单车手册",
        "txt": "健身单车手册.txt",
        "prefixes": ("Manual14", "exercise_bikes"),
    },
    "fitness_tracker": {
        "manual_dir": "健身追踪器手册",
        "txt": "健身追踪器手册.txt",
        "prefixes": ("Manual16", "fitness_trackers"),
    },
    "fridge": {
        "manual_dir": "冰箱手册",
        "txt": "冰箱手册.txt",
        "prefixes": ("Manual17", "fridge"),
    },
    "generator": {
        "manual_dir": "发电机手册",
        "txt": "发电机手册.txt",
        "prefixes": ("Manual18", "generator"),
    },
    "keyboard": {
        "manual_dir": "功能键盘手册",
        "txt": "功能键盘手册.txt",
        "prefixes": ("Manual21", "function_keyboard"),
    },
    "rideon_motorcycle": {
        "manual_dir": "儿童电动摩托车手册",
        "txt": "儿童电动摩托车手册.txt",
        "prefixes": ("Manual26", "rideon_motorcycle"),
    },
    "bluetooth_mouse": {
        "manual_dir": "蓝牙激光鼠标手册",
        "txt": "蓝牙激光鼠标手册.txt",
        "prefixes": ("Manual27",),
    },
    "oven": {
        "manual_dir": "烤箱手册",
        "txt": "烤箱手册.txt",
        "prefixes": ("oven", "Manual28"),
    },
    "camera": {
        "manual_dir": "相机手册",
        "txt": "相机手册.txt",
        "prefixes": ("Manual29", "Camera", "hybrid_instant_camera"),
    },
    "pump": {
        "manual_dir": "水泵手册",
        "txt": "水泵手册.txt",
        "prefixes": ("Manual31", "pump"),
    },
    "thermostat": {
        "manual_dir": "可编程温控器手册",
        "txt": "可编程温控器手册.txt",
        "prefixes": ("Manual36", "thermostat"),
    },
    "vr": {
        "manual_dir": "VR头显手册",
        "txt": "VR头显手册.txt",
        "prefixes": ("Manual38", "vr"),
    },
    "jetski": {
        "manual_dir": "摩托艇手册",
        "txt": "摩托艇手册.txt",
        "prefixes": ("Manual40", "jetski"),
    },
}


# 函数说明: 读取文件，并转换成后续处理需要的数据结构。
def read_jsonl(path: Path) -> list[dict]:
    """说明：读取输入文件并转换为后续流程使用的数据结构。"""
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# 函数说明: 把处理结果写回文件，保持下游脚本可直接读取。
def write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    """说明：把处理结果写入目标文件，保持下游脚本可直接读取。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    # 文件说明: 使用上下文管理器读写文件，确保资源及时关闭。
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


# 函数说明: 处理图片 ID、图片引用或图文绑定关系。
def image_id_from_ref(ref) -> str:
    """说明：提取或规范化图片引用，保证提交中的图片 ID 可追踪。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if isinstance(ref, str):
        return ref
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if isinstance(ref, dict):
        return str(ref.get("image_id") or ref.get("id") or "").strip()
    return ""


# 函数说明: 汇总分散在多个结构里的信息，供后续步骤使用。
def collect_relation_images(rel: dict) -> list[str]:
    """说明：汇总分散在 claim 或 relation 中的信息，供审计或写回使用。"""
    values = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for key in ("answer_image_refs", "image_refs"):
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for ref in rel.get(key) or []:
            image_id = image_id_from_ref(ref)
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if image_id and image_id not in values:
                values.append(image_id)
    return values


# 函数说明: 统一文本形式，便于匹配、比较和去重。
def normalize_text(text: str) -> str:
    """说明：规范化文本表示，便于比较、匹配和去重。"""
    text = re.sub(r"\s+", "", text or "")
    return text


# 函数说明: 计算候选记录的匹配分，作为排序和筛选依据。
def char_score(query: str, target: str) -> int:
    """说明：计算文本或候选记录的匹配分，用于排序和筛选。"""
    query = normalize_text(query)
    target = normalize_text(target)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not query or not target:
        return 0
    score = 0
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for n in (6, 5, 4, 3, 2):
        seen = set()
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for i in range(max(0, len(query) - n + 1)):
            gram = query[i : i + n]
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if gram in seen or gram == "<PIC>":
                continue
            seen.add(gram)
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if gram in target:
                score += n * n
    return score


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def pic_context_rows(txt: str) -> list[dict]:
    """说明：处理 pic_context_rows 这一步的核心逻辑，供主流程或其他函数复用。"""
    rows = []
    matches = list(re.finditer(r"<PIC>", txt))
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for idx, match in enumerate(matches):
        before = txt[max(0, match.start() - 260) : match.start()]
        after = txt[match.end() : min(len(txt), match.end() + 260)]
        heading = ""
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for line in reversed(before.splitlines()):
            line = line.strip()
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if line.startswith("#"):
                heading = line.lstrip("#").strip()
                break
        rows.append(
            {
                "pic_index": idx,
                "heading": heading,
                "before": before.replace("\n", " ").strip(),
                "after": after.replace("\n", " ").strip(),
                "context": (before + " <PIC> " + after).replace("\n", " ").strip(),
            }
        )
    return rows


# 函数说明: 处理图片 ID、图片引用或图文绑定关系。
def official_images(prefixes: tuple[str, ...]) -> list[dict]:
    """说明：扫描官方插图目录，得到当前手册可用的图片集合。"""
    rows = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for path in sorted(IMAGE_DIR.iterdir(), key=lambda p: p.name.lower()):
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not path.is_file():
            continue
        stem = path.stem
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not any(stem == prefix or stem.startswith(prefix + "_") for prefix in prefixes):
            continue
        number = None
        m = re.search(r"_(\d+)$", stem)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if m:
            number = int(m.group(1))
        rows.append({"image_id": stem, "file": str(path), "number": number, "suffix": path.suffix.lower()})
    return rows


# 函数说明: 加载配置、缓存或知识库数据，并做基础校验。
def load_font(size: int):
    """说明：加载配置或数据文件，并做必要的默认值处理。"""
    candidates = [
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"),
        Path("C:/Windows/Fonts/arial.ttf"),
    ]
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for candidate in candidates:
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if candidate.exists():
            return ImageFont.truetype(str(candidate), size=size)
    return ImageFont.load_default()


# 函数说明: 生成统一格式的引用、字典或输出行。
def make_contact_sheets(images: list[dict], out_dir: Path, cols: int = 4, thumb_w: int = 260, thumb_h: int = 210) -> list[Path]:
    """说明：构造规范化记录或图片引用，避免各处手写字段不一致。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    font = load_font(18)
    small = load_font(14)
    rows_per_sheet = 5
    per_sheet = cols * rows_per_sheet
    written = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for sheet_index in range(0, len(images), per_sheet):
        chunk = images[sheet_index : sheet_index + per_sheet]
        cell_w = thumb_w + 28
        cell_h = thumb_h + 58
        sheet = Image.new("RGB", (cols * cell_w, rows_per_sheet * cell_h), "white")
        draw = ImageDraw.Draw(sheet)
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for i, item in enumerate(chunk):
            x = (i % cols) * cell_w + 14
            y = (i // cols) * cell_h + 12
            # 异常说明: 这段可能受外部文件或 API 影响，需要捕获异常便于审计。
            try:
                # 文件说明: 使用上下文管理器读写文件，确保资源及时关闭。
                with Image.open(item["file"]) as im:
                    im = im.convert("RGB")
                    im.thumbnail((thumb_w, thumb_h), Image.LANCZOS)
                    tx = x + (thumb_w - im.width) // 2
                    ty = y + 26 + (thumb_h - im.height) // 2
                    sheet.paste(im, (tx, ty))
            except Exception as exc:
                draw.text((x, y + 50), f"open failed: {exc}", fill="red", font=small)
            draw.text((x, y), item["image_id"], fill="black", font=font)
            draw.rectangle((x, y + 26, x + thumb_w, y + 26 + thumb_h), outline="#999999", width=1)
        out_path = out_dir / f"contact_sheet_{sheet_index // per_sheet + 1:02d}.jpg"
        sheet.save(out_path, quality=92)
        written.append(out_path)
    return written


# 函数说明: 处理 relation 关系组的 claim、parent 和图片引用。
def relation_rows(relations: list[dict], claims: dict[str, dict]) -> list[dict]:
    """说明：处理 relation 关系组的 claim、parent、图片等结构字段。"""
    rows = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for rel in relations:
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if rel.get("retrieval_suppressed"):
            continue
        claim_texts = []
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for cid in rel.get("claim_ids") or []:
            text = claims.get(cid, {}).get("clean_text") or ""
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if text:
                claim_texts.append(text)
        rows.append(
            {
                "relation_group_id": rel.get("relation_group_id", ""),
                "topic_group": rel.get("topic_group", ""),
                "group_title": rel.get("group_title", ""),
                "display_mode": rel.get("display_mode", ""),
                "answer_image_refs": "|".join(collect_relation_images(rel)),
                "claim_count": len(rel.get("claim_ids") or []),
                "claim_text": " ".join(claim_texts),
            }
        )
    return rows


# 函数说明: 生成统一格式的引用、字典或输出行。
def make_candidate_rows(pic_rows: list[dict], rel_rows: list[dict]) -> list[dict]:
    """说明：构造规范化记录或图片引用，避免各处手写字段不一致。"""
    out = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for pic in pic_rows:
        scored = []
        query = " ".join([pic["heading"], pic["before"], pic["after"]])
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for rel in rel_rows:
            target = " ".join([rel["topic_group"], rel["group_title"], rel["claim_text"]])
            scored.append((char_score(query, target), rel))
        scored.sort(key=lambda item: item[0], reverse=True)
        top = [item for item in scored[:8] if item[0] > 0]
        out.append(
            {
                "pic_index": pic["pic_index"],
                "heading": pic["heading"],
                "context": pic["context"],
                "candidate_relations": " || ".join(
                    f"{score}:{rel['relation_group_id']}:{rel['topic_group']}:{rel['group_title']}" for score, rel in top
                ),
            }
        )
    return out


# 函数说明: 脚本主入口，负责参数解析和串联完整处理流程。
def main() -> None:
    """说明：命令行入口，负责解析参数并串联完整处理流程。"""
    parser = argparse.ArgumentParser(description="Prepare Chinese manual image/PIC alignment review materials.")
    parser.add_argument("--manual", choices=sorted(MANUALS), required=True)
    parser.add_argument("--cols", type=int, default=4)
    args = parser.parse_args()

    cfg = MANUALS[args.manual]
    manual_dir = BASE / cfg["manual_dir"]
    out_dir = OUT_ROOT / cfg["manual_dir"]
    txt = (OFFICIAL / cfg["txt"]).read_text(encoding="utf-8")
    claims_list = read_jsonl(manual_dir / "clean_official_claims.jsonl")
    claims = {row["claim_id"]: row for row in claims_list}
    relations = read_jsonl(manual_dir / "claim_relations.jsonl")

    pics = pic_context_rows(txt)
    images = official_images(tuple(cfg["prefixes"]))
    rel_rows = relation_rows(relations, claims)
    candidates = make_candidate_rows(pics, rel_rows)

    write_csv(out_dir / "pic_contexts.csv", pics, ["pic_index", "heading", "before", "after", "context"])
    write_csv(out_dir / "official_images.csv", images, ["image_id", "file", "number", "suffix"])
    write_csv(
        out_dir / "active_relations.csv",
        rel_rows,
        ["relation_group_id", "topic_group", "group_title", "display_mode", "answer_image_refs", "claim_count", "claim_text"],
    )
    write_csv(out_dir / "pic_candidate_relations.csv", candidates, ["pic_index", "heading", "context", "candidate_relations"])

    current_rows = []
    used = set()
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for rel in relations:
        refs = collect_relation_images(rel)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if refs:
            used.update(refs)
            current_rows.append(
                {
                    "relation_group_id": rel.get("relation_group_id", ""),
                    "topic_group": rel.get("topic_group", ""),
                    "group_title": rel.get("group_title", ""),
                    "images": "|".join(refs),
                }
            )
    write_csv(out_dir / "current_relation_image_bindings.csv", current_rows, ["relation_group_id", "topic_group", "group_title", "images"])

    image_ids = {row["image_id"] for row in images}
    missing = sorted(image_ids - used)
    extra = sorted(used - image_ids)
    write_csv(out_dir / "coverage.csv", [{"metric": "pic_markers", "value": len(pics)}, {"metric": "official_images", "value": len(images)}, {"metric": "bound_images", "value": len(used & image_ids)}, {"metric": "missing_images", "value": len(missing)}, {"metric": "extra_bound_not_in_official_prefix", "value": len(extra)}], ["metric", "value"])
    write_csv(out_dir / "missing_images.csv", [{"image_id": image_id} for image_id in missing], ["image_id"])
    write_csv(out_dir / "extra_bound_images.csv", [{"image_id": image_id} for image_id in extra], ["image_id"])

    sheets = make_contact_sheets(images, out_dir / "contact_sheets", cols=args.cols)
    print(f"manual={cfg['manual_dir']}")
    print(f"pic_markers={len(pics)} official_images={len(images)} bound={len(used & image_ids)} missing={len(missing)} extra={len(extra)}")
    print(f"out={out_dir}")
    print("contact_sheets:")
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for path in sheets:
        print(f"  {path}")


# 主入口：直接运行本文件时从这里开始执行。
if __name__ == "__main__":
    main()
