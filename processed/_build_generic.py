# -*- coding: utf-8 -*-
"""
脚本说明：通用中文手册构建脚本，用规则切分父块、claim 和基础质量标签。

代码流程：
- 输入单本或通用中文手册 txt。
- 用通用规则切分文本并生成基础 claim。
- 输出基础三层知识库文件。
- 通用构建质量不一定足够，需要后续 relation/topic 人工修。

说明：本文件已补充中文注释，重点解释数据流、关键规则和主入口；业务逻辑保持不变。
"""
import json, os, re
from collections import Counter

# 路径配置：ROOT 指向本脚本读取或写入的关键目录/文件。
ROOT = os.path.dirname(os.path.abspath(__file__))
# 路径配置：KB 指向本脚本读取或写入的关键目录/文件。
KB = os.path.join(ROOT, "..", "知识库")
# 全局配置：CFG 是后续流程复用的常量。
CFG = json.load(open(os.path.join(KB, "manual_origin_qc_config.json"), encoding="utf-8"))
# 全局配置：MANS 是后续流程复用的常量。
MANS = {m.get("target_official_txt"): m for m in CFG["manuals"]}

# 全局配置：EN2ZH 是后续流程复用的常量。
EN2ZH = {
    "safety_warning": "安全警告", "operation_step": "操作步骤",
    "maintenance_cleaning": "维护清洁", "usage_constraint": "使用限制",
    "part_description": "部件说明", "troubleshooting_solution": "故障解决方法",
    "troubleshooting_cause": "故障原因", "troubleshooting_symptom": "故障现象",
    "specification": "规格参数", "installation_requirement": "安装要求",
    "image_reference": "图片引用", "image_caption": "图片说明",
    "table_field": "表格字段", "table_of_contents": "目录", "other": "其他",
}

# 正则配置：LABEL_RE 用于识别和清洗特定文本模式。
LABEL_RE = re.compile(r"^[A-Za-z][\)）]")           # 拉丁字母标号。
# 正则配置：CIRCLE_RE 用于识别和清洗特定文本模式。
CIRCLE_RE = re.compile(r"^[①-⑳]")                    # 圆圈数字标号。
# 正则配置：CODE_RE 用于识别和清洗特定文本模式。
CODE_RE = re.compile(r"^(?:AE\d{3,}\s*)")
# 全局配置：ENUM_LEAD 是后续流程复用的常量。
ENUM_LEAD = re.compile(r"^(?:(?:\d+(?:\.\d+)*\.?|[A-Za-z]\.|[IVXivx]{1,4}\.)\s+|[•·>\-—*]\s*)")
# 全局配置：TITLE_DETACH 是后续流程复用的常量。
TITLE_DETACH = re.compile(r"^([一-鿿]{2,8})\s+(?=\S)")

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def nonws(s):
    """说明：处理 nonws 这一步的核心逻辑，供主流程或其他函数复用。"""
    return sum(1 for c in s if not c.isspace())

# 按句末和枚举标记拆分一行文本，并跟踪偏移。
ENUM_BREAK = re.compile(r"(?:(?<=\s))(?:#\s*)?(?:[0-9]{1,2}\.|[A-Za-z]\.|[IVXivx]{1,4}\.|[•·>])\s")

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def line_units(line, base):
    """说明：处理 line_units 这一步的核心逻辑，供主流程或其他函数复用。"""
    breaks = {0, len(line)}
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for i, ch in enumerate(line):
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if ch in "。！？":
            breaks.add(i + 1)
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for m in ENUM_BREAK.finditer(line):
        breaks.add(m.start())
    bs = sorted(b for b in breaks if 0 <= b <= len(line))
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for a, b in zip(bs, bs[1:]):
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if b > a:
            yield base + a, base + b, line[a:b]

# 函数说明: 清理文本噪声，避免影响检索、回答或提交格式。
def clean_unit(u):
    """说明：清洗文本中的噪声格式，避免影响检索或提交格式。"""
    s = u.replace("<PIC>", " ").strip()   # 去掉图片占位后再判断文本是否有独立事实价值。
    s = re.sub(r"^#\s*", "", s)
    s = CODE_RE.sub("", s)
    s = ENUM_LEAD.sub("", s)
    s = re.sub(r"^#\s*", "", s)            # 去掉标题标记，避免把 Markdown 符号当成正文。
    s = ENUM_LEAD.sub("", s).strip()
    m = TITLE_DETACH.match(s)             # detach inline CJK section title ("简介 本…")
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if m and "：" not in s[:m.end()]:
        s = s[m.end():]
    return s.strip()

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def claimable(ct, raw):
    """说明：处理 claimable 这一步的核心逻辑，供主流程或其他函数复用。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not ct:
        return False
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if re.fullmatch(r"(?:AE\d+|[A-Za-z0-9 ]+|[\W_]+)", ct):   # 纯编号、纯英文占位或符号噪声不生成 claim。
        return False
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if ct.endswith("：") or ct.endswith(":"):                 # 引导句 lead-in
        return False
    return (("。" in ct) or ("！" in ct) or ("？" in ct) or ("<PIC>" in raw)
            or bool(CIRCLE_RE.match(ct)) or bool(LABEL_RE.match(ct)) or len(ct) >= 14)

# --------------------------------------------------------------- 输入输出工具
def classify(ct, raw):
    """说明：处理 classify 这一步的核心逻辑，供主流程或其他函数复用。"""
    t = ct
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not t.strip() and "<PIC>" in raw:
        return "image_reference"
    danger = ("警告", "危险", "切勿", "严禁", "请勿", "易燃", "有毒", "触电", "火灾",
              "灼伤", "中毒", "窒息", "高温", "烫", "死亡", "重伤", "受伤", "爆")
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if any(w in t for w in danger):
        return "safety_warning"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if any(w in t for w in ("故障", "无法启动", "不发电", "无法启动", "排除", "不工作", "熄火")):
        return "troubleshooting_solution"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if any(w in t for w in ("规格", "技术参数", "尺寸", "型号", "额定", "电压", "功率",
                             "频率", "容量", "转速", "辛烷值", "SAE", "Hz", "rpm")):
        return "specification"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if any(w in t for w in ("清洁", "清洗", "擦拭", "保养", "润滑", "更换机油", "维护",
                             "清除", "积碳", "滤芯", "滤网")):
        return "maintenance_cleaning"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if any(w in t for w in ("安装", "接地", "固定", "基座", "隔离开关", "缠绕")):
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if any(w in t for w in ("接地", "隔离开关", "基座", "固定")):
            return "installation_requirement"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if re.match(r"^\d+\.", ct) or any(w in t for w in ("取下", "拆下", "打开", "关闭",
            "旋转", "连接", "插入", "按下", "启动", "拉动", "置于", "添加", "安装", "调节",
            "选择", "设置", "下载", "更新", "切换", "展开", "夹住", "拔出")):
        return "operation_step"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if any(w in t for w in ("保修", "保证", "责任", "法定权利", "RMA", "经销商", "退货",
                            "换货", "免责", "担保")):
        return "other"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if CIRCLE_RE.match(ct) or any(w in t for w in ("部件", "名称", "标识", "面板",
                                                    "指示灯", "插座", "旋钮", "开关")):
        return "part_description"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if any(w in t for w in ("必须", "务必", "应", "不得", "仅", "适用", "禁止")):
        return "usage_constraint"
    return "other"

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def is_toc(body):
    """说明：处理 is_toc 这一步的核心逻辑，供主流程或其他函数复用。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if body.startswith("目录"):
        return True
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if "……" in body:
        return True
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if len(re.findall(r"\s\d{2}(?:\s|$)", body)) >= 3:
        return True
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if len(re.findall(r"\sA-\d", body)) >= 2:
        return True
    return False

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def build(name):
    """说明：处理 build 这一步的核心逻辑，供主流程或其他函数复用。"""
    arr = json.load(open(os.path.join(KB, "赛事官方的知识库", name + ".txt"), encoding="utf-8"))
    TEXT, IMG = arr[0], arr[1]
    N = len(TEXT)
    cfg = MANS.get(name + ".txt", {})
    product = cfg.get("target_product", name.replace("手册", ""))
    grade = cfg.get("grade", "A")
    pdf = name + ".pdf"
    # doc_id 取主要图片 ID 前缀。
    prefixes = Counter(re.sub(r"_\d+$", "", i) for i in IMG)
    doc_id = prefixes.most_common(1)[0][0] if IMG else name

    # 设置图片绑定模式。
    pic_total = TEXT.count("<PIC>")
    exact = (pic_total == len(IMG))
    pic_positions = []
    p = TEXT.find("<PIC>")
    # 循环说明: 按条件持续推进处理，直到达到终止状态。
    while p >= 0:
        pic_positions.append(p)
        p = TEXT.find("<PIC>", p + 1)
    img_assign = {}
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for idx, pos in enumerate(pic_positions):
        iid = IMG[idx] if idx < len(IMG) else None
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if exact:
            bs, conf = "bound_verified", "high"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        elif iid is not None:
            bs, conf = "bound_probable", "medium_low"
        else:
            bs, conf = "unbound_minor_mismatch", "low"
        img_assign[pos] = (idx, iid, bs, conf)

    # 按行首标题标记定位章节切分点。
    cuts = [i for i in range(N) if TEXT[i] == "#" and (i == 0 or TEXT[i-1] == "\n")
            and i + 1 < N and TEXT[i+1] == " "]
    segs = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for k, c in enumerate(cuts):
        s = 0 if k == 0 else c
        e = cuts[k+1] if k + 1 < len(cuts) else N
        segs.append((s, e))
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not segs:
        segs = [(0, N)]

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def label_of(start):
        """说明：处理 label_of 这一步的核心逻辑，供主流程或其他函数复用。"""
        hstart = start if TEXT[start:start+2] == "# " else (cuts[0] if (cuts and start == 0) else start)
        nl = TEXT.find("\n", hstart)
        body = TEXT[hstart:(nl if nl >= 0 else N)]
        body = body[2:] if body.startswith("# ") else body
        return body

    parents, claims, metadata, rejected = [], [], [], []
    pc = cl = md = 0
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for (start, end) in segs:
        seg = TEXT[start:end]
        body = label_of(start)
        # 目录内容进入 metadata。
        if is_toc(body):
            md += 1
            metadata.append({
                "metadata_id": f"{doc_id}_meta_{md:03d}", "doc_id": doc_id,
                "metadata_type": "table_of_contents", "chunk_type": "目录",
                "chunk_type_en": "table_of_contents", "text": seg,
                "official_text_span": {"char_start": start, "char_end": end},
                "reason": "目录/章节索引，非正文知识。", "toc_only_body_missing": None,
                "cleaning_status": "metadata_only",
            })
            continue
        # --------------------------------------------------------------- 输入输出工具
        b = body.split("<PIC>")[0]
        b = re.split(r"[。！？]", b)[0]
        b = b.split("# ")[0]
        b = re.sub(r"^(?:AE\d{3,}\s*)+", "", b)
        b = ENUM_LEAD.sub("", b).strip()
        m = re.match(r"^([^ ]{1,16})(?:\s|$)", b)
        section = (m.group(1) if m else b[:24]).strip(" .，,、:：") or "正文"

        pc += 1
        pid = f"{doc_id}_p_{pc:03d}"
        clean_text = "\n".join((ln[2:] if ln.startswith("# ") else ln) for ln in seg.split("\n"))
        clean_text = clean_text.replace("<PIC>", "").strip()

        child_ids, seg_imgs = [], []
        off = start
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for ln in seg.split("\n"):
            ln_start, ln_end = off, off + len(ln)
            off = ln_end + 1
            # 循环说明: 遍历当前集合，对每个元素执行相同处理。
            for u0, u1, raw in line_units(ln, ln_start):
                # 收集当前文本单元中的图片引用。
                unit_imgs = []
                for pos, (pi, iid, bs, conf) in img_assign.items():
                    # 条件说明: 根据当前数据状态选择不同处理分支。
                    if u0 <= pos < u1:
                        unit_imgs.append({"image_id": iid, "pic_index": pi,
                                          "binding_status": bs, "confidence": conf,
                                          "evidence": ("pic==image_id(%d)，顺序绑定" % len(IMG))
                                          if exact else ("pic(%d)!=image_id(%d)，数量不匹配，疑似对位"
                                                         % (pic_total, len(IMG)))})
                seg_imgs.extend(unit_imgs)
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if ln.startswith("# ") and u0 == ln_start:
                    head_ct = clean_unit(raw)
                    # 标题开头的文本单元只取真实正文部分生成 claim。
                    if not claimable(head_ct, raw):
                        continue
                ct = clean_unit(raw)
                raw_np = raw.replace("<PIC>", " ").strip()
                # 内联或独立标题片段只进入父块，例如“<PIC># 注意”，不单独生成 claim。
                if raw_np.startswith("#") and not (any(p in ct for p in "。！？") or len(ct) >= 14):
                    continue
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if not claimable(ct, raw):
                    continue
                en = classify(ct, raw)
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if unit_imgs:
                    en = "image_caption" if (CIRCLE_RE.match(ct) or LABEL_RE.match(ct) or len(ct) < 14) and en == "other" else en
                review = bool(unit_imgs) and not exact
                weight = 0.4 if review else 1.0
                flags = []
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if unit_imgs and not exact:
                    flags = ["image_count_mismatch", "image_dependent"]
                cl += 1
                cid = f"{doc_id}_c_{cl:04d}"
                child_ids.append(cid)
                claims.append({
                    "claim_id": cid, "parent_chunk_id": pid, "doc_id": doc_id,
                    "product": product, "chunk_type": EN2ZH[en], "chunk_type_en": en,
                    "source_language": "zh", "clean_text": ct,
                    "official_text_span": {"char_start": u0, "char_end": u1},
                    "page_start": None, "page_end": None,
                    "claim_action": "keep_official_unverified", "confidence": "medium_low",
                    "review_required": review, "image_refs": unit_imgs,
                    "caution_flags": flags, "retrieval_text": f"{section}：{ct}",
                    "answer_weight": weight, "cleaning_status": "clean",
                })
        preview = any(c["review_required"] for c in claims if c["parent_chunk_id"] == pid)
        parents.append({
            "parent_chunk_id": pid, "doc_id": doc_id, "product": product,
            "source_pdf": pdf, "source_grade": grade,
            "target_official_txt": name + ".txt", "source_language": "zh",
            "section": section, "section_path": [product, section],
            "clean_text": clean_text,
            "official_text_span": {"char_start": start, "char_end": end},
            "page_start": None, "page_end": None, "child_claim_ids": child_ids,
            "claim_actions_summary": dict(Counter(
                c["claim_action"] for c in claims if c["parent_chunk_id"] == pid)),
            "confidence": "medium_low", "review_required": preview,
            "image_refs": seg_imgs, "retrieval_text": clean_text,
            "answer_weight": 1.0, "cleaning_status": "clean",
        })

    # ---- 覆盖率统计 ------------------------------------------------------
    covered = bytearray(N)
    for blk, key in [(parents, "official_text_span"), (metadata, "official_text_span"),
                     (rejected, "official_text_span")]:
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for r in blk:
            s, e = r[key]["char_start"], r[key]["char_end"]
            # 循环说明: 遍历当前集合，对每个元素执行相同处理。
            for i in range(s, e):
                covered[i] = 1
    effective = nonws(TEXT)
    uncovered_spans, uncovered = [], 0
    i = 0
    # 循环说明: 按条件持续推进处理，直到达到终止状态。
    while i < N:
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not covered[i] and not TEXT[i].isspace():
            j = i
            # 循环说明: 按条件持续推进处理，直到达到终止状态。
            while j < N and not covered[j]:
                j += 1
            nw = nonws(TEXT[i:j])
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if nw:
                uncovered += nw
                uncovered_spans.append({"char_start": i, "char_end": j, "preview": TEXT[i:j][:40]})
            i = j
        else:
            i += 1
    uratio = round(uncovered / effective, 6) if effective else 0.0
    coverage = {
        "doc_id": doc_id, "target_official_txt": name + ".txt",
        "official_total_chars": N, "effective_official_chars": effective,
        "clean_parent_covered_chars": sum(nonws(TEXT[p["official_text_span"]["char_start"]:p["official_text_span"]["char_end"]]) for p in parents),
        "claim_indexed_chars": sum(nonws(TEXT[c["official_text_span"]["char_start"]:c["official_text_span"]["char_end"]]) for c in claims),
        "metadata_chars": sum(nonws(m["text"]) for m in metadata),
        "rejected_chars": sum(nonws(r["official_text"]) for r in rejected),
        "uncovered_chars": uncovered, "uncovered_ratio": uratio,
        "uncovered_spans": uncovered_spans, "coverage_passed": uratio <= 0.02,
        "note": "structural pilot：parent+metadata 连续平铺整段官方正文；未做 PDF 交叉核验。",
    }
    actions = Counter(c["claim_action"] for c in claims)
    summary = {
        "doc_id": doc_id, "product": product, "target_official_txt": name + ".txt",
        "grade": grade, "pdf_cross_check": False,
        "parent_chunk_count": len(parents), "claim_count": len(claims),
        "metadata_count": len(metadata), "rejected_count": len(rejected),
        "pdf_only_reference_count": 0,
        "keep_verified_count": actions.get("keep_verified", 0),
        "corrected_text_count": actions.get("corrected_text", 0),
        "keep_official_unverified_count": actions.get("keep_official_unverified", 0),
        "needs_human_review_count": actions.get("needs_human_review", 0),
        "review_required_count": sum(1 for c in claims if c["review_required"]),
        "coverage_passed": coverage["coverage_passed"], "uncovered_ratio": uratio,
        "pic_count": pic_total, "image_id_count": len(IMG),
        "image_binding": "bound_verified(顺序)" if exact else "bound_probable(数量不匹配)",
        "sections": [p["section"] for p in parents],
        "warnings": [
            "结构试点：未对照 PDF 核验，全部 claim 为 keep_official_unverified(medium_low)。",
            "证据不足，未做 reject；rejected/pdf_only 为空，待 PDF 核验阶段补充。",
        ] + ([] if exact else
             ["图片数量不匹配(pic=%d, image_id=%d)，图片 claim 为 bound_probable/unbound，review_required=true，answer_weight<=0.4。"
              % (pic_total, len(IMG))]),
    }
    align = {
        "doc_id": doc_id, "target_official_txt": name + ".txt", "source_pdf": pdf,
        "source_grade": grade, "product": product, "pdf_cross_check": False,
        "title_match": None, "brand_match": None, "model_or_series_match": None,
        "section_match": None, "pdf_evidence_found": None,
        "pic_count": pic_total, "image_id_count": len(IMG),
        "image_binding_policy": "sequential_bound_verified" if exact else "sequential_bound_probable_count_mismatch",
        "notes": "结构全覆盖试点(仅官方 txt)。section 取自正文实际章节标题；TOC 入 metadata；"
                 "未做 PDF 交叉核验，故无 keep_verified/pollution/pdf_only 判定。coverage_passed=%s。"
                 % coverage["coverage_passed"],
    }

    out = os.path.join(ROOT, "pilot_cleaning_v2", name)
    os.makedirs(out, exist_ok=True)

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def wl(fn, rows):
        """说明：把 JSONL 结果写到指定输出文件。"""
        # 文件说明: 使用上下文管理器读写文件，确保资源及时关闭。
        with open(os.path.join(out, fn), "w", encoding="utf-8") as f:
            # 循环说明: 遍历当前集合，对每个元素执行相同处理。
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def wj(fn, obj):
        """说明：把 JSON 对象写到指定输出文件。"""
        json.dump(obj, open(os.path.join(out, fn), "w", encoding="utf-8-sig"),
                  ensure_ascii=False, indent=2)

    wl("clean_parent_chunks.jsonl", parents)
    wl("clean_official_claims.jsonl", claims)
    wl("metadata_chunks.jsonl", metadata)
    wl("rejected_official_chunks.jsonl", rejected)
    wl("pdf_only_reference.jsonl", [])
    wj("manual_alignment_report.json", align)
    wj("coverage_report.json", coverage)
    wj("run_summary.json", summary)

    print("[%s] doc_id=%s parents=%d claims=%d meta=%d rej=%d | pic=%d img=%d exact=%s"
          % (name, doc_id, len(parents), len(claims), len(metadata), len(rejected),
             pic_total, len(IMG), exact))
    print("   effective=%d parent_cov=%d uncovered=%d ratio=%.4f passed=%s review=%d"
          % (effective, coverage["clean_parent_covered_chars"], uncovered, uratio,
             coverage["coverage_passed"], summary["review_required_count"]))
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if uncovered_spans:
        print("   UNCOVERED:", uncovered_spans[:5])

# 循环说明: 遍历当前集合，对每个元素执行相同处理。
for nm in ["发电机手册", "功能键盘手册"]:
    build(nm)
