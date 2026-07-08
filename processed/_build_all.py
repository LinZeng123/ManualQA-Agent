# -*- coding: utf-8 -*-
"""
脚本说明：中文知识库批量构建脚本，从官方 txt 抽取父块、claim、元数据和覆盖报告。

代码流程：
- 输入官方中文手册 txt、配置文件和插图标记。
- 批量切分父块、抽 claim、分类安全/步骤/规格等类型。
- 输出三层 JSONL、覆盖报告和 run_summary。
- 该脚本偏重重建，运行前要确认是否会覆盖现有高质量修复。

说明：本文件已补充中文注释，重点解释数据流、关键规则和主入口；业务逻辑保持不变。
"""
import json, os, re, glob
from collections import Counter

# 路径配置：ROOT 指向本脚本读取或写入的关键目录/文件。
ROOT = os.path.dirname(os.path.abspath(__file__))
# 路径配置：KB 指向本脚本读取或写入的关键目录/文件。
KB = os.path.join(ROOT, "..", "知识库")
# 全局配置：SRCDIR 是后续流程复用的常量。
SRCDIR = os.path.join(KB, "赛事官方的知识库")
# 全局配置：CFG 是后续流程复用的常量。
CFG = json.load(open(os.path.join(KB, "manual_origin_qc_config.json"), encoding="utf-8"))
# 全局配置：MANS 是后续流程复用的常量。
MANS = {m.get("target_official_txt"): m for m in CFG["manuals"]}
# 全局配置：SKIP 是后续流程复用的常量。
SKIP = {"VR头显手册"}   # 该手册已经由 PDF 校验版本清洗过。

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
LABEL_RE = re.compile(r"^[A-Za-z][\)）]")
# 正则配置：CIRCLE_RE 用于识别和清洗特定文本模式。
CIRCLE_RE = re.compile(r"^[①-⑳]")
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

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def _fix_escapes(s):
    """说明：处理 _fix_escapes 这一步的核心逻辑，供主流程或其他函数复用。"""
    return re.sub(r'\\(?!["\\/bfnrtu])', r'\\\\', s)

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def load(path):
    """说明：处理 load 这一步的核心逻辑，供主流程或其他函数复用。"""
    raw = open(path, encoding="utf-8").read()
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for cand in (raw, _fix_escapes(raw)):
        # 异常说明: 这段可能受外部文件或 API 影响，需要捕获异常便于审计。
        try:
            v = json.loads(cand, strict=False)
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if isinstance(v, list) and v and isinstance(v[0], str):
                return [(v[0], v[1] if len(v) > 1 else [])]
        except Exception:
            pass
    items = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for line in raw.splitlines():
        line = line.strip()
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not line:
            continue
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for cand in (line, _fix_escapes(line)):
            # 异常说明: 这段可能受外部文件或 API 影响，需要捕获异常便于审计。
            try:
                v = json.loads(cand, strict=False)
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if isinstance(v, list) and v and isinstance(v[0], str):
                    items.append((v[0], v[1] if len(v) > 1 else []))
                    break
            except Exception:
                pass
    return items

# 函数说明: 识别问题意图或特殊场景，用于决定后续策略。
def detect_lang(text):
    """说明：识别问题意图或文本类别，用于路由和回答策略选择。"""
    a = sum(1 for c in text[:4000] if ord(c) < 128)
    return "en" if a / max(1, len(text[:4000])) > 0.7 else "zh"

# ---- 子句/子单元切分 ------------------------------------------------
ENUM_BREAK = re.compile(r"(?:(?<=\s))(?:#\s*)?(?:\d+(?:\.\d+)*\.|[A-Za-z]\.|[IVXivx]{1,4}\.|[•·>])\s")

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def line_units(line, base, lang):
    """说明：处理 line_units 这一步的核心逻辑，供主流程或其他函数复用。"""
    breaks = {0, len(line)}
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for i, ch in enumerate(line):
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if lang == "zh":
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if ch in "。！？":
                breaks.add(i + 1)
        else:  # 未命中枚举切分点时继续向后扫描。
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if ch in ".!?" and (i + 1 >= len(line) or line[i+1] == " "):
                breaks.add(i + 1)
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for m in ENUM_BREAK.finditer(line):
        breaks.add(m.start())
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for m in re.finditer(r"(?<=\s)#\s", line):   # inline "# 子标题" -> break before it
        breaks.add(m.start())
    bs = sorted(b for b in breaks if 0 <= b <= len(line))
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for a, b in zip(bs, bs[1:]):
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if b > a:
            yield base + a, base + b, line[a:b]

# 函数说明: 清理文本噪声，避免影响检索、回答或提交格式。
def clean_unit(u, lang):
    """说明：清洗文本中的噪声格式，避免影响检索或提交格式。"""
    s = u.replace("<PIC>", " ").strip()
    s = re.sub(r"^#\s*", "", s)
    s = CODE_RE.sub("", s)
    s = ENUM_LEAD.sub("", s)
    s = re.sub(r"^#\s*", "", s)
    s = ENUM_LEAD.sub("", s).strip()
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if lang == "zh":
        m = TITLE_DETACH.match(s)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if m and "：" not in s[:m.end()]:
            s = s[m.end():]
    s = re.sub(r"^#\s*", "", s).strip()   # 去掉标题标记，保留真正正文用于 claim 判断。
    return s

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def claimable(ct, raw, lang):
    """说明：处理 claimable 这一步的核心逻辑，供主流程或其他函数复用。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not ct:
        return False
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if re.fullmatch(r"(?:AE\d+|[A-Za-z0-9 ]+|[\W_]+)", ct) and lang == "zh":
        return False
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if ct.endswith("：") or ct.endswith(":"):
        return False
    term = ("。" in ct or "！" in ct or "？" in ct) if lang == "zh" else \
           bool(re.search(r"[.!?](?:\s|$)", ct))
    minlen = 14 if lang == "zh" else 24
    return (term or ("<PIC>" in raw) or bool(CIRCLE_RE.match(ct))
            or bool(LABEL_RE.match(ct)) or len(ct) >= minlen)

# 全局配置：ZH_DANGER 是后续流程复用的常量。
ZH_DANGER = ("警告", "危险", "切勿", "严禁", "请勿", "易燃", "有毒", "触电", "火灾",
             "灼伤", "中毒", "窒息", "高温", "烫", "死亡", "重伤", "受伤", "爆", "小心")
# 全局配置：EN_DANGER 是后续流程复用的常量。
EN_DANGER = ("warning", "caution", "danger", "do not", "never", "risk", "hazard",
             "injury", "death", "fire", "shock", "burn", "toxic", "flammable", "avoid")

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def classify(ct, raw, lang):
    """说明：处理 classify 这一步的核心逻辑，供主流程或其他函数复用。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not ct.strip() and "<PIC>" in raw:
        return "image_reference"
    t = ct.lower() if lang == "en" else ct
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if lang == "zh":
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if any(w in t for w in ZH_DANGER):
            return "safety_warning"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if any(w in t for w in ("故障", "无法启动", "不发电", "排除", "不工作", "熄火")):
            return "troubleshooting_solution"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if any(w in t for w in ("规格", "技术参数", "尺寸", "型号", "额定", "电压", "功率",
                                 "频率", "容量", "转速", "辛烷值")):
            return "specification"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if any(w in t for w in ("清洁", "清洗", "擦拭", "保养", "润滑", "维护", "清除",
                                 "积碳", "滤芯", "滤网")):
            return "maintenance_cleaning"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if any(w in t for w in ("接地", "隔离开关", "基座", "固定")):
            return "installation_requirement"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if re.match(r"^\d+\.", ct) or any(w in t for w in ("取下", "拆下", "打开", "关闭",
                "旋转", "连接", "插入", "按下", "启动", "拉动", "置于", "添加", "安装", "调节",
                "选择", "设置", "下载", "更新", "切换", "展开", "夹住", "拔出", "按住")):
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
    else:  # 普通事实默认作为其他类型处理。
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if any(w in t for w in EN_DANGER):
            return "safety_warning"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if any(w in t for w in ("troubleshoot", "does not", "will not", "won't", "fault",
                                "malfunction", "problem", "fails to")):
            return "troubleshooting_solution"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if any(w in t for w in ("specification", "dimensions", "voltage", "watt", "hz",
                                "rpm", "weight", "rating", "capacity", "model no")):
            return "specification"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if any(w in t for w in ("clean", "wipe", "maintenance", "lubricate", "filter",
                                "grease", "service the")):
            return "maintenance_cleaning"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if any(w in t for w in ("install", "mounting", "ground", "earth", "secure the")):
            return "installation_requirement"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if re.match(r"^\d+\.", ct) or any(w in t for w in ("press", "turn", "connect",
                "insert", "remove", "open", "close", "push", "pull", "select", "attach",
                "align", "plug", "set the", "rotate", "tighten", "loosen", "switch")):
            return "operation_step"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if any(w in t for w in ("warranty", "liability", "rma", "dealer", "return", "refund")):
            return "other"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if CIRCLE_RE.match(ct) or LABEL_RE.match(ct) or any(w in t for w in
                ("nomenclature", "part names", "components", "indicator", "connector",
                 "button", "switch", "panel", "socket")):
            return "part_description"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if any(w in t for w in ("must", "should", "only", "do not use", "shall")):
            return "usage_constraint"
        return "other"

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def is_toc(body, lang):
    """说明：处理 is_toc 这一步的核心逻辑，供主流程或其他函数复用。"""
    head = body.strip()[:30]
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if re.match(r"^(目录|内容\b|Contents|CONTENTS|Table of Contents)", head, re.I):
        return True
    dotted = len(re.findall(r"…|\.{3,}", body))
    pagelike = len(re.findall(r"\s\d{1,3}(?:\s|$)", body)) + len(re.findall(r"\d-\d", body))
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if dotted >= 3 and pagelike >= 5:
        return True
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if lang == "en" and len(re.findall(r"\.\s*\d+", body)) >= 5 and dotted >= 3:
        return True
    return False

# 函数说明: 根据上游输入构建下游需要的结构化记录。
def build_doc(text, imgs, lang, product, grade, pdf, target_txt, doc_id, smart=False):
    """说明：把上游原始数据转换为下游需要的结构化结果。"""
    TEXT, IMG, N = text, imgs, len(text)
    pic_total = TEXT.count("<PIC>")
    exact = (pic_total == len(IMG)) and len(IMG) > 0
    pic_pos = []
    p = TEXT.find("<PIC>")
    # 循环说明: 按条件持续推进处理，直到达到终止状态。
    while p >= 0:
        pic_pos.append(p); p = TEXT.find("<PIC>", p + 1)
    img_assign = {}
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for idx, pos in enumerate(pic_pos):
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

    allhash = [i for i in range(N) if TEXT[i] == "#" and (i == 0 or TEXT[i-1] == "\n")
               and i + 1 < N and TEXT[i+1] == " "]
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not smart:
        cuts = allhash
    else:
        # 智能切分：只有短标题才作为父块边界。
        # 智能切分：只有短标题才作为父块边界。
        # 运行页眉和句子中的 # 标记不切断父块，避免吞掉真实章节内容。
        # 句子型 # 标记仍可在后续阶段生成 claim。
        def htitle(i):
            """说明：处理 htitle 这一步的核心逻辑，供主流程或其他函数复用。"""
            nl = TEXT.find("\n", i)
            return TEXT[i+2:(nl if nl >= 0 else N)].strip()
        # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
        def is_title(t):
            # --------------------------------------------------------------- 输入输出工具
            # 注意：不要把英文句点当成标题结束符，例如“1. 连接电源时”仍然是标题。
            """说明：处理 is_title 这一步的核心逻辑，供主流程或其他函数复用。"""
            return bool(t) and not re.search(r"[。！？]", t) and len(t) <= 18 \
                and not t.endswith(("：", ":"))
        titles = [htitle(i) for i in allhash]
        freq = Counter(t for t in titles if is_title(t))
        runhdr = {t for t, c in freq.items() if c >= 3}
        cuts = [i for i, t in zip(allhash, titles) if is_title(t) and t not in runhdr]
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not cuts:
            cuts = [0]
    # 在每个切分点生成片段，前言单独保留。
    # 在每个切分点生成片段，前言部分单独保留，避免第一个真实边界被吞掉。
    pts = sorted(set([0] + cuts + [N]))
    segs = [(pts[k], pts[k+1]) for k in range(len(pts) - 1) if pts[k+1] > pts[k]]
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not segs:
        segs = [(0, N)]

    # 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
    def label_of(start):
        """说明：处理 label_of 这一步的核心逻辑，供主流程或其他函数复用。"""
        hstart = start if TEXT[start:start+2] == "# " else (cuts[0] if (cuts and start == 0) else start)
        nl = TEXT.find("\n", hstart)
        body = TEXT[hstart:(nl if nl >= 0 else N)]
        return body[2:] if body.startswith("# ") else body

    parents, claims, metadata, rejected = [], [], [], []
    pc = cl = md = 0
    # 预扫描目录标记，避免目录路由导致父块为空。
    toc_flags = [is_toc(label_of(s), lang) for (s, e) in segs]
    if all(toc_flags):
        toc_flags = [False] * len(segs)
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for si, (start, end) in enumerate(segs):
        seg = TEXT[start:end]
        body = label_of(start)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if toc_flags[si]:
            md += 1
            metadata.append({
                "metadata_id": f"{doc_id}_meta_{md:03d}", "doc_id": doc_id,
                "metadata_type": "table_of_contents", "chunk_type": "目录" if lang == "zh" else "table_of_contents",
                "chunk_type_en": "table_of_contents", "text": seg,
                "official_text_span": {"char_start": start, "char_end": end},
                "reason": "table_of_contents / index", "toc_only_body_missing": None,
                "cleaning_status": "metadata_only"})
            continue
        # 生成章节标签。
        b = body.split("<PIC>")[0]
        b = re.split(r"[。！？]" if lang == "zh" else r"\.\s", b)[0]
        b = b.split("# ")[0]
        b = re.sub(r"^(?:AE\d{3,}\s*)+", "", b)
        b = ENUM_LEAD.sub("", b).strip()
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if lang == "zh":
            m = re.match(r"^([^ ]{1,16})(?:\s|$)", b)
            section = (m.group(1) if m else b[:24])
        else:
            m = re.match(r"^(.{2,40}?)(?:\.\s|  |$)", b)
            section = (m.group(1) if m else b[:40])
        section = section.strip(" .，,、:：") or ("正文" if lang == "zh" else "Body")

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
            for u0, u1, raw in line_units(ln, ln_start, lang):
                unit_imgs = []
                # 循环说明: 遍历当前集合，对每个元素执行相同处理。
                for pos, (pi, iid, bs, conf) in img_assign.items():
                    # 条件说明: 根据当前数据状态选择不同处理分支。
                    if u0 <= pos < u1:
                        unit_imgs.append({"image_id": iid, "pic_index": pi,
                            "binding_status": bs, "confidence": conf,
                            "evidence": ("pic==image_id, sequential" if exact
                                         else "pic!=image_id count mismatch")})
                seg_imgs.extend(unit_imgs)
                ct = clean_unit(raw, lang)
                raw_np = raw.replace("<PIC>", " ").strip()
                # 标题片段只有包含真实句子或图片时才生成 claim。
                # 不能只根据长度判断，否则章节标题会漏进 claim。
                if raw_np.startswith("#"):
                    has_term = (("。" in ct or "！" in ct or "？" in ct) if lang == "zh"
                                else bool(re.search(r"[.!?](?:\s|$)", ct)))
                    # 条件说明: 根据当前数据状态选择不同处理分支。
                    if not (has_term or "<PIC>" in raw):
                        continue
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if not claimable(ct, raw, lang):
                    continue
                en = classify(ct, raw, lang)
                # 条件说明: 根据当前数据状态选择不同处理分支。
                if unit_imgs and en == "other" and (CIRCLE_RE.match(ct) or LABEL_RE.match(ct)
                                                    or len(ct) < (14 if lang == "zh" else 24)):
                    en = "image_caption"
                review = bool(unit_imgs) and not exact
                weight = 0.4 if review else 1.0
                flags = ["image_count_mismatch", "image_dependent"] if (unit_imgs and not exact) else []
                cl += 1
                cid = f"{doc_id}_c_{cl:04d}"
                child_ids.append(cid)
                claims.append({
                    "claim_id": cid, "parent_chunk_id": pid, "doc_id": doc_id,
                    "product": product,
                    "chunk_type": (EN2ZH[en] if lang == "zh" else en),
                    "chunk_type_en": en, "source_language": lang, "clean_text": ct,
                    "official_text_span": {"char_start": u0, "char_end": u1},
                    "page_start": None, "page_end": None,
                    "claim_action": "keep_official_unverified", "confidence": "medium_low",
                    "review_required": review, "image_refs": unit_imgs,
                    "caution_flags": flags, "retrieval_text": f"{section}: {ct}",
                    "answer_weight": weight, "cleaning_status": "clean"})
        preview = any(c["review_required"] for c in claims if c["parent_chunk_id"] == pid)
        parents.append({
            "parent_chunk_id": pid, "doc_id": doc_id, "product": product,
            "source_pdf": pdf, "source_grade": grade, "target_official_txt": target_txt,
            "source_language": lang, "section": section, "section_path": [product, section],
            "clean_text": clean_text,
            "official_text_span": {"char_start": start, "char_end": end},
            "page_start": None, "page_end": None, "child_claim_ids": child_ids,
            "claim_actions_summary": dict(Counter(c["claim_action"] for c in claims if c["parent_chunk_id"] == pid)),
            "confidence": "medium_low", "review_required": preview, "image_refs": seg_imgs,
            "retrieval_text": clean_text, "answer_weight": 1.0, "cleaning_status": "clean"})

    # ---- 覆盖率统计 ------------------------------------------------------
    covered = bytearray(N)
    for r in parents + metadata + rejected:
        sp = r["official_text_span"]
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for i in range(sp["char_start"], sp["char_end"]):
            covered[i] = 1
    eff = nonws(TEXT)
    unc, uspans, i = 0, [], 0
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
                unc += nw; uspans.append({"char_start": i, "char_end": j, "preview": TEXT[i:j][:40]})
            i = j
        else:
            i += 1
    cov = {"doc_id": doc_id, "official_total_chars": N, "effective_official_chars": eff,
           "clean_parent_covered_chars": sum(nonws(TEXT[p["official_text_span"]["char_start"]:p["official_text_span"]["char_end"]]) for p in parents),
           "claim_indexed_chars": sum(nonws(TEXT[c["official_text_span"]["char_start"]:c["official_text_span"]["char_end"]]) for c in claims),
           "metadata_chars": sum(nonws(m["text"]) for m in metadata),
           "rejected_chars": 0, "uncovered_chars": unc,
           "uncovered_ratio": round(unc / eff, 6) if eff else 0.0,
           "uncovered_spans": uspans[:20], "coverage_passed": (unc / eff if eff else 0) <= 0.02,
           "pic_count": pic_total, "image_id_count": len(IMG), "image_exact": exact}
    return parents, claims, metadata, rejected, cov

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def wl(path, rows):
    """说明：把 JSONL 结果写到指定输出文件。"""
    # 文件说明: 使用上下文管理器读写文件，确保资源及时关闭。
    with open(path, "w", encoding="utf-8") as f:
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def wj(path, obj):
    """说明：把 JSON 对象写到指定输出文件。"""
    json.dump(obj, open(path, "w", encoding="utf-8-sig"), ensure_ascii=False, indent=2)

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def emit(name, parents, claims, metadata, rejected, covs, lang, grade, pdf):
    """说明：处理 emit 这一步的核心逻辑，供主流程或其他函数复用。"""
    out = os.path.join(ROOT, "pilot_cleaning_v2", name)
    os.makedirs(out, exist_ok=True)
    wl(os.path.join(out, "clean_parent_chunks.jsonl"), parents)
    wl(os.path.join(out, "clean_official_claims.jsonl"), claims)
    wl(os.path.join(out, "metadata_chunks.jsonl"), metadata)
    wl(os.path.join(out, "rejected_official_chunks.jsonl"), rejected)
    wl(os.path.join(out, "pdf_only_reference.jsonl"), [])
    # ---- 覆盖率统计 ------------------------------------------------------
    tot_eff = sum(c["effective_official_chars"] for c in covs)
    tot_unc = sum(c["uncovered_chars"] for c in covs)
    coverage = {"target_official_txt": name + ".txt", "source_language": lang,
                "doc_count": len(covs),
                "effective_official_chars": tot_eff,
                "clean_parent_covered_chars": sum(c["clean_parent_covered_chars"] for c in covs),
                "claim_indexed_chars": sum(c["claim_indexed_chars"] for c in covs),
                "metadata_chars": sum(c["metadata_chars"] for c in covs),
                "uncovered_chars": tot_unc,
                "uncovered_ratio": round(tot_unc / tot_eff, 6) if tot_eff else 0.0,
                "coverage_passed": (tot_unc / tot_eff if tot_eff else 0) <= 0.02,
                "per_doc": covs,
                "note": "structural pilot：parent+metadata 平铺覆盖；未做 PDF 交叉核验。"}
    actions = Counter(c["claim_action"] for c in claims)
    any_mismatch = any(not c["image_exact"] for c in covs)
    summary = {"target_official_txt": name + ".txt", "source_language": lang, "grade": grade,
               "pdf_cross_check": False, "doc_count": len(covs),
               "parent_chunk_count": len(parents), "claim_count": len(claims),
               "metadata_count": len(metadata), "rejected_count": len(rejected),
               "pdf_only_reference_count": 0,
               "keep_verified_count": actions.get("keep_verified", 0),
               "corrected_text_count": actions.get("corrected_text", 0),
               "keep_official_unverified_count": actions.get("keep_official_unverified", 0),
               "needs_human_review_count": actions.get("needs_human_review", 0),
               "review_required_count": sum(1 for c in claims if c["review_required"]),
               "coverage_passed": coverage["coverage_passed"],
               "uncovered_ratio": coverage["uncovered_ratio"],
               "sections": [p["section"] for p in parents][:80],
               "warnings": ["结构试点：未对照 PDF 核验，全部 claim 为 keep_official_unverified(medium_low)。",
                            "证据不足，未做 reject；rejected/pdf_only 为空，待 PDF 核验阶段补充。"]
                           + (["部分文档图片数量不匹配，相关 claim 为 bound_probable/unbound，review_required=true。"] if any_mismatch else [])}
    align = {"target_official_txt": name + ".txt", "source_language": lang, "source_pdf": pdf,
             "source_grade": grade, "pdf_cross_check": False, "doc_count": len(covs),
             "title_match": None, "brand_match": None, "section_match": None,
             "notes": "结构全覆盖试点(仅官方 txt)；TOC 入 metadata；未做 PDF 交叉核验。coverage_passed=%s。"
                      % coverage["coverage_passed"]}
    wj(os.path.join(out, "coverage_report.json"), coverage)
    wj(os.path.join(out, "run_summary.json"), summary)
    wj(os.path.join(out, "manual_alignment_report.json"), align)
    return coverage, summary

import shutil
# --------------------------------------------------------------- 输入输出工具
RESEG = {"冰箱手册", "吹风机手册", "健身单车手册", "儿童电动摩托车手册",
         "烤箱手册", "电钻手册", "空气净化器手册"}
# 全局配置：ONLY 是后续流程复用的常量。
ONLY = RESEG  # 本次只重切这些手册，其余手册保持原状态。
# 全局配置：STD 是后续流程复用的常量。
STD = {"clean_parent_chunks.jsonl", "clean_official_claims.jsonl", "metadata_chunks.jsonl",
       "rejected_official_chunks.jsonl", "pdf_only_reference.jsonl", "coverage_report.json",
       "run_summary.json", "manual_alignment_report.json"}

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def backup_enrichment(name):
    """说明：在覆盖知识库前创建备份，降低批量修复风险。"""
    d = os.path.join(ROOT, "pilot_cleaning_v2", name)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not os.path.isdir(d):
        return []
    moved = []
    files = [f for f in os.listdir(d) if os.path.isfile(os.path.join(d, f))]
    enriched = any(f not in STD and f.endswith(".jsonl") for f in files)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not enriched:
        return []
    bdir = os.path.join(d, "_enriched_backup")
    os.makedirs(bdir, exist_ok=True)
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for f in files:
        # 备份非标准文件，以及带人工增强的 claim/parent 文件。
        if (f not in STD) or f in ("clean_official_claims.jsonl", "clean_parent_chunks.jsonl"):
            shutil.copy2(os.path.join(d, f), os.path.join(bdir, f))
            moved.append(f)
    return moved

results = []
# 循环说明: 遍历当前集合，对每个元素执行相同处理。
for f in sorted(glob.glob(os.path.join(SRCDIR, "*.txt"))):
    name = os.path.splitext(os.path.basename(f))[0]
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if name in SKIP or name not in ONLY:
        continue
    bk = backup_enrichment(name)
    docs = load(f)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not docs:
        results.append((name, "LOAD_FAIL", 0, 0, 0, None)); continue
    cfg = MANS.get(name + ".txt", {})
    grade = cfg.get("grade", "A")
    pdf = name + ".pdf"
    product = cfg.get("target_product", name.replace("手册", ""))
    P, C, M, R, COVS = [], [], [], [], []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for (text, imgs) in docs:
        lang = detect_lang(text)
        pref = Counter(re.sub(r"_\d+$", "", i) for i in imgs)
        doc_id = pref.most_common(1)[0][0] if imgs else (name + "_d%d" % (len(COVS) + 1))
        prod = product if len(docs) == 1 else doc_id
        p, c, m, r, cov = build_doc(text, imgs, lang, prod, grade, pdf, name + ".txt",
                                    doc_id, smart=(name in RESEG))
        P += p; C += c; M += m; R += r; COVS.append(cov)
    lang0 = COVS[0] and detect_lang(docs[0][0])
    coverage, summary = emit(name, P, C, M, R, COVS, lang0, grade, pdf)
    results.append((name, "OK", len(P), len(C), len(M), coverage["coverage_passed"],
                    coverage["uncovered_ratio"], len(docs), bk))

print("%-18s %-4s %6s %6s %5s %6s %8s %4s" % ("manual", "st", "par", "clm", "meta", "pass", "unc", "doc"))
allpass = True
# 循环说明: 遍历当前集合，对每个元素执行相同处理。
for r in results:
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if r[1] != "OK":
        print("%-18s %s" % (r[0], r[1])); allpass = False; continue
    note = ("  [备份增强: %s]" % ",".join(r[8])) if len(r) > 8 and r[8] else ""
    print("%-18s %-4s %6d %6d %5d %6s %8.4f %4d%s" % (r[0], "OK", r[2], r[3], r[4], r[5], r[6], r[7], note))
    allpass = allpass and r[5]
print("ALL_COVERAGE_PASSED =", allpass)
