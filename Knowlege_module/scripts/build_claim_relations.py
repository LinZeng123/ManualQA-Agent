"""
脚本说明：关系组构建脚本，把同一父块内的 claim 聚合成可回答、可出图的 relation。

代码流程：
- 输入父块和 claim 文件。
- 按标题、步骤、安全语义和图片聚合成 relation。
- 输出 claim_relations.jsonl。
- 关系组是最终答案组织和图片绑定的核心层。

说明：本文件已补充中文注释，重点解释数据流、关键规则和主入口；业务逻辑保持不变。
"""

import argparse
import json
import re
from collections import OrderedDict, defaultdict
from pathlib import Path


# 正则配置：BULLET_RE 用于识别和清洗特定文本模式。
BULLET_RE = re.compile(r"^\s*(?:[・•·●○▪\-*]|[0-9]+[.)、）]|[A-Za-z][.)、）])\s*")
# 正则配置：STEP_RE 用于识别和清洗特定文本模式。
STEP_RE = re.compile(r"^\s*[0-9]+[.)、）]\s*")
# 正则配置：HASH_HEADING_RE 用于识别和清洗特定文本模式。
HASH_HEADING_RE = re.compile(r"#\s*([^#\n]{1,120})")


# 规则配置：TROUBLE_WORDS 保存意图识别、分类或检索加权用的关键词。
TROUBLE_WORDS = (
    "故障", "排除", "问题", "无法", "不能", "不启动", "不运行", "不工作", "不亮",
    "异常", "报错", "错误", "漏水", "异味", "噪音", "不干净", "不制冷", "不加热",
    "不转", "卡住", "失灵", "无响应", "不显示", "失败", "过热",
)

# 规则配置：PROCEDURE_WORDS 保存意图识别、分类或检索加权用的关键词。
PROCEDURE_WORDS = (
    "安装", "设置", "启动", "关闭", "连接", "清洁", "维护", "保养", "拆卸",
    "更换", "调节", "操作", "使用", "佩戴", "充电", "运输", "存放", "添加",
    "装入", "取下", "检查", "校准", "配对", "组装",
)

# 规则配置：SAFETY_WORDS 保存意图识别、分类或检索加权用的关键词。
SAFETY_WORDS = ("安全", "警告", "注意", "危险", "小心", "禁止", "请勿", "切勿")

# 规则配置：DEFINITION_TERMS 保存意图识别、分类或检索加权用的关键词。
DEFINITION_TERMS = ("危险", "警告", "注意", "小心")


# 函数说明: 读取文件，并转换成后续处理需要的数据结构。
def read_jsonl(path):
    """说明：读取输入文件并转换为后续流程使用的数据结构。"""
    rows = []
    # 文件说明: 使用上下文管理器读写文件，确保资源及时关闭。
    with path.open("r", encoding="utf-8") as f:
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for line in f:
            line = line.strip()
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if line:
                rows.append(json.loads(line))
    return rows


# 函数说明: 把处理结果写回文件，保持下游脚本可直接读取。
def write_jsonl(path, rows):
    """说明：把处理结果写入目标文件，保持下游脚本可直接读取。"""
    # 文件说明: 使用上下文管理器读写文件，确保资源及时关闭。
    with path.open("w", encoding="utf-8", newline="\n") as f:
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
            f.write("\n")


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def trim_title(text, fallback=None, max_len=64):
    """说明：处理 trim_title 这一步的核心逻辑，供主流程或其他函数复用。"""
    text = (text or "").strip()
    text = text.replace("\u3000", " ")
    text = BULLET_RE.sub("", text).strip()
    text = re.sub(r"^[>#\s]+", "", text).strip()
    text = re.sub(r"\s+", " ", text)
    text = text.strip("：:。；;，,、 \t\r\n")

    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not text and fallback:
        text = str(fallback).strip()

    split_patterns = [
        r"\s*>>>\s*",
        r"[，,]?\s*否则",
        r"[，,]?\s*以免",
        r"[・•·]\s*",
        r"\s+C\s+",
        r"[。；;]\s*",
        r"\s+[>#]\s+",
        r"\s{2,}",
    ]
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for pattern in split_patterns:
        parts = re.split(pattern, text, maxsplit=1)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if len(parts) > 1 and 2 <= len(parts[0]) <= max_len:
            text = parts[0].strip()
            break

    # 条件说明: 根据当前数据状态选择不同处理分支。
    if len(text) > max_len:
        cut = text[:max_len]
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for sep in ("，", "、", "；", ";", "。", " "):
            idx = cut.rfind(sep)
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if idx >= 8:
                cut = cut[:idx]
                break
        text = cut.strip("：:。；;，,、 ")

    return text or (fallback or "未命名关系组")


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def text_prefix(text):
    """说明：处理 text_prefix 这一步的核心逻辑，供主流程或其他函数复用。"""
    text = (text or "").strip()
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if "：" in text:
        return text.split("：", 1)[0].strip()
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if ":" in text:
        return text.split(":", 1)[0].strip()
    return ""


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def retrieval_prefix(claim):
    """说明：处理 retrieval_prefix 这一步的核心逻辑，供主流程或其他函数复用。"""
    rt = claim.get("retrieval_text") or ""
    prefix = text_prefix(rt)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if prefix and len(prefix) <= 48:
        return trim_title(prefix)
    return ""


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def heading_from_hash_fragment(fragment):
    """说明：处理 heading_from_hash_fragment 这一步的核心逻辑，供主流程或其他函数复用。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not fragment:
        return ""
    fragment = fragment.strip()
    fragment = re.split(r"[#\n]", fragment, maxsplit=1)[0].strip()
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not fragment:
        return ""
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for sep in ("・", "•", "·", "。", "；", ";"):
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if sep in fragment:
            fragment = fragment.split(sep, 1)[0]
            break
    # 标题后直接跟正文时，只保留前面较短、适合做标题的片段。
    if len(fragment) > 36:
        for sep in (" ", "，", "、", "：", ":"):
            idx = fragment.find(sep)
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if 2 <= idx <= 36:
                fragment = fragment[:idx]
                break
    title = trim_title(fragment, fallback="", max_len=36)
    return "" if title == "未命名关系组" else title


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def heading_from_claim_text(text):
    """说明：处理 heading_from_claim_text 这一步的核心逻辑，供主流程或其他函数复用。"""
    t = (text or "").strip()
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not t:
        return ""

    # 标题和第一个项目符号粘在一起时，先拆出标题部分，例如“餐具洗不干净・餐具未有序放置”。
    m = re.match(r"^([^・•·#>\n。；;：:]{2,36})[・•·]", t)
    if m and not BULLET_RE.match(t):
        return trim_title(m.group(1), max_len=36)

    # 标题和说明性备注粘在一起时，先拆出标题部分，例如“厨具上的装饰图案脱落 C 带装饰的...”。
    m = re.match(r"^([^#>\n。；;：:]{2,36})\s+C\s+", t)
    if m and not BULLET_RE.match(t):
        return trim_title(m.group(1), max_len=36)

    # 条件说明: 根据当前数据状态选择不同处理分支。
    if "#" in t:
        tail = t.rsplit("#", 1)[-1]
        h = heading_from_hash_fragment(tail)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if h:
            return h

    # 较短的独立问题或步骤标题可以作为关系组标题。
    stripped = trim_title(t, max_len=36)
    sentence_like = t.rstrip().endswith(("。", ".", "！", "!", "？", "?"))
    phenomenon_words = tuple(w for w in TROUBLE_WORDS if w not in ("故障", "错误", "失败"))
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if (
        2 <= len(stripped) <= 24
        and stripped == t.strip("：:。；;，,、 ")
        and not any(p in t for p in ("，", ",", "；", ";"))
        and not BULLET_RE.match(t)
        and not STEP_RE.match(t)
        and not t.startswith(">")
        and (not sentence_like or any(w in stripped for w in phenomenon_words + SAFETY_WORDS))
    ):
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if any(w in stripped for w in TROUBLE_WORDS + PROCEDURE_WORDS + SAFETY_WORDS):
            return stripped

    return ""


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def is_toc_like(text):
    """说明：处理 is_toc_like 这一步的核心逻辑，供主流程或其他函数复用。"""
    t = text or ""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if "\t" in t and len(re.findall(r"\d+", t)) >= 4:
        return True
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if len(t) > 80 and len(re.findall(r"[\u4e00-\u9fffA-Za-z]+[\t ]+\d+", t)) >= 3:
        return True
    return False


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def is_troubleshooting(parent, claims, title=""):
    """说明：处理 is_troubleshooting 这一步的核心逻辑，供主流程或其他函数复用。"""
    hay = " ".join([title or "", parent.get("section") or ""])
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if re.search(r"(故障排查|故障排除|故障诊断|故障处理|问题排查|问题排除|疑难|常见问题)", hay):
        return True
    phenomenon_words = tuple(w for w in TROUBLE_WORDS if w not in ("故障", "错误", "失败"))
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if any(w in hay for w in phenomenon_words):
        return True
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for c in claims:
        txt = c.get("clean_text") or ""
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if ">>>" in txt or txt.strip().startswith(">"):
            return True
    return False


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def mostly_step_claims(claims):
    """说明：处理 mostly_step_claims 这一步的核心逻辑，供主流程或其他函数复用。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not claims:
        return False
    stepish = 0
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for c in claims:
        text = c.get("clean_text") or ""
        ctype = c.get("chunk_type_en") or ""
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if ctype in ("operation_step", "maintenance_cleaning", "installation_requirement"):
            stepish += 1
        # 条件说明: 根据当前数据状态选择不同处理分支。
        elif STEP_RE.match(text):
            stepish += 1
    return stepish / max(len(claims), 1) >= 0.45


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def mostly_safety_claims(claims, title=""):
    """说明：处理 mostly_safety_claims 这一步的核心逻辑，供主流程或其他函数复用。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if any(w in (title or "") for w in SAFETY_WORDS):
        return True
    safety = 0
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for c in claims:
        ctype = c.get("chunk_type_en") or ""
        txt = c.get("clean_text") or ""
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if ctype in ("safety_warning", "usage_constraint"):
            safety += 1
        # 条件说明: 根据当前数据状态选择不同处理分支。
        elif any(w in txt[:12] for w in SAFETY_WORDS):
            safety += 1
    return safety / max(len(claims), 1) >= 0.35


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def is_definition_group(parent, claims, title=""):
    """说明：处理 is_definition_group 这一步的核心逻辑，供主流程或其他函数复用。"""
    hay = " ".join([title or "", parent.get("section") or "", " ".join((c.get("clean_text") or "")[:16] for c in claims[:8])])
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if "定义" in hay or "符号" in hay or "标识" in hay:
        term_hits = 0
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for c in claims[:12]:
            txt = (c.get("clean_text") or "").strip()
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if any(txt.startswith(term + "：") or txt.startswith(term + ":") for term in DEFINITION_TERMS):
                term_hits += 1
        return term_hits >= 2 or "定义" in hay
    return False


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def choose_topic(parent, product):
    """说明：处理 choose_topic 这一步的核心逻辑，供主流程或其他函数复用。"""
    path = parent.get("section_path") or []
    candidates = [p for p in path if p and p != product]
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if candidates:
        return trim_title(candidates[0])
    section = parent.get("section") or product
    return trim_title(section or product)


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def choose_relation_topic(parent, parent_claims, product):
    """说明：处理 choose_relation_topic 这一步的核心逻辑，供主流程或其他函数复用。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if is_troubleshooting(parent, parent_claims, parent.get("section") or ""):
        section = parent.get("section") or ""
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if "排除" in section:
            return "故障排除"
        return "故障排查"
    return choose_topic(parent, product)


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def assign_subheadings(parent, claims):
    """说明：处理 assign_subheadings 这一步的核心逻辑，供主流程或其他函数复用。"""
    parent_text = parent.get("clean_text") or ""
    current = trim_title(parent.get("section") or retrieval_prefix(claims[0]) if claims else parent.get("section"))
    cursor = 0
    assigned = {}

    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for c in claims:
        claim_text = c.get("clean_text") or ""
        pos = -1
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if claim_text:
            pos = parent_text.find(claim_text, cursor)
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if pos < 0 and len(claim_text) > 24:
                pos = parent_text.find(claim_text[:24], cursor)

        # 条件说明: 根据当前数据状态选择不同处理分支。
        if pos >= 0:
            between = parent_text[cursor:pos]
            matches = list(HASH_HEADING_RE.finditer(between))
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if matches:
                current = heading_from_hash_fragment(matches[-1].group(1)) or current

        claim_heading = heading_from_claim_text(claim_text)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if claim_heading:
            current = claim_heading

        assigned[c.get("claim_id")] = current

        # 条件说明: 根据当前数据状态选择不同处理分支。
        if pos >= 0:
            cursor = pos + max(len(claim_text), 1)

    return assigned


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def natural_start(claim):
    """说明：处理 natural_start 这一步的核心逻辑，供主流程或其他函数复用。"""
    text = (claim.get("clean_text") or "").strip()
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not text:
        return False
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if text.startswith(">"):
        return False
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if BULLET_RE.match(text):
        return True
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if STEP_RE.match(text):
        return True
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if heading_from_claim_text(text):
        return True
    return False


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def split_large_segment(parent, claims, title, max_size):
    """说明：处理 split_large_segment 这一步的核心逻辑，供主流程或其他函数复用。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if len(claims) <= max_size:
        return [(title, claims)]

    trouble = is_troubleshooting(parent, claims, title)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if trouble:
        return split_windows(title, claims, max_size=max(max_size, 60))

    groups = []
    current = []
    current_title = title
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for c in claims:
        starts = natural_start(c)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if starts and current and len(current) >= 2:
            groups.append((current_title, current))
            current = []
            h = heading_from_claim_text(c.get("clean_text") or "")
            current_title = h or trim_title(c.get("clean_text"), fallback=title)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not current:
            h = heading_from_claim_text(c.get("clean_text") or "")
            current_title = h or trim_title(c.get("clean_text"), fallback=title)
        current.append(c)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if len(current) >= max_size:
            groups.append((current_title, current))
            current = []
            current_title = title

    # 条件说明: 根据当前数据状态选择不同处理分支。
    if current:
        groups.append((current_title, current))
    return groups


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def split_windows(title, claims, max_size):
    """说明：处理 split_windows 这一步的核心逻辑，供主流程或其他函数复用。"""
    groups = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for i in range(0, len(claims), max_size):
        chunk = claims[i : i + max_size]
        suffix = "" if len(claims) <= max_size else "（{0}）".format(i // max_size + 1)
        groups.append((title + suffix, chunk))
    return groups


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def group_parent_claims(parent, claims):
    """说明：处理 group_parent_claims 这一步的核心逻辑，供主流程或其他函数复用。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not claims:
        return []

    # 如果旧数据已有人工增强字段，则优先保留人工增强结果。
    if any(c.get("relation_group") or c.get("chunk_subtype") for c in claims):
        buckets = OrderedDict()
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for c in claims:
            key = c.get("relation_group") or c.get("chunk_subtype") or retrieval_prefix(c) or parent.get("section")
            key = trim_title(key)
            buckets.setdefault(key, []).append(c)
        return [(k, v) for k, v in buckets.items()]

    # 条件说明: 根据当前数据状态选择不同处理分支。
    if len(claims) == 1:
        return [(trim_title(parent.get("section") or retrieval_prefix(claims[0]) or claims[0].get("clean_text")), claims)]

    assigned = assign_subheadings(parent, claims)
    sequential = []
    current_key = None
    current_claims = []

    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for c in claims:
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if is_toc_like(c.get("clean_text")):
            key = "目录信息"
        else:
            key = assigned.get(c.get("claim_id")) or retrieval_prefix(c) or parent.get("section")
            key = trim_title(key)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if current_key is not None and key != current_key:
            sequential.append((current_key, current_claims))
            current_claims = []
        current_key = key
        current_claims.append(c)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if current_claims:
        sequential.append((current_key, current_claims))

    refined = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for title, seg_claims in sequential:
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if is_troubleshooting(parent, seg_claims, title):
            max_size = 60
        # 条件说明: 根据当前数据状态选择不同处理分支。
        elif mostly_step_claims(seg_claims):
            max_size = 24
        # 条件说明: 根据当前数据状态选择不同处理分支。
        elif mostly_safety_claims(seg_claims, title):
            max_size = 8 if len(seg_claims) > 12 else 16
        else:
            max_size = 12
        refined.extend(split_large_segment(parent, seg_claims, title, max_size))

    return refined


# 函数说明: 处理图片 ID、图片引用或图文绑定关系。
def unique_image_refs(claims):
    """说明：处理 unique_image_refs 这一步的核心逻辑，供主流程或其他函数复用。"""
    refs = []
    seen = set()
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for c in claims:
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if "image_count_mismatch" in (c.get("caution_flags") or []):
            continue
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for ref in c.get("image_refs") or []:
            key = (ref.get("image_id"), ref.get("pic_index"))
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if not key[0] or key in seen:
                continue
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if ref.get("binding_status") == "bound_verified" or ref.get("confidence") == "high":
                refs.append(ref)
                seen.add(key)
    return refs


# 函数说明: 根据标题、正文或元数据推断类型和回答范围。
def infer_relation_type(parent, claims, title):
    """说明：根据文本、claim 和标题推断类型或回答范围。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if len(claims) == 1:
        return "exact_claim_group"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if is_definition_group(parent, claims, title):
        return "signal_word_definition_group"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if is_troubleshooting(parent, claims, title):
        return "troubleshooting_group"
    ctype_set = set(c.get("chunk_type_en") or "" for c in claims)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if "image_caption" in ctype_set and unique_image_refs(claims):
        return "figure_or_caption_group"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if "part_description" in ctype_set and unique_image_refs(claims):
        return "figure_label_group"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if mostly_safety_claims(claims, title):
        return "safety_precaution_group"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if mostly_step_claims(claims) or any(w in title for w in PROCEDURE_WORDS):
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if "maintenance_cleaning" in ctype_set or any(w in title for w in ("清洁", "维护", "保养")):
            return "maintenance_procedure_group"
        return "procedure_group"
    spec_count = sum(1 for c in claims if (c.get("chunk_type_en") or "") == "specification")
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if spec_count / max(len(claims), 1) >= 0.5:
        return "specification_group"
    return "same_topic_group"


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def evidence_for(relation_type, count):
    """说明：处理 evidence_for 这一步的核心逻辑，供主流程或其他函数复用。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if relation_type == "troubleshooting_group":
        return "claims grouped by troubleshooting phenomenon with adjacent causes, consequences, or actions"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if relation_type in ("procedure_group", "maintenance_procedure_group"):
        return "contiguous operation or maintenance claims in the same manual section"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if relation_type == "signal_word_definition_group":
        return "contiguous definition or symbol explanation claims in the same manual section"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if relation_type in ("figure_label_group", "figure_or_caption_group"):
        return "contiguous figure, caption, or part-label claims with direct image references"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if relation_type == "safety_precaution_group":
        return "contiguous safety, warning, caution, or usage-limit claims in the same manual section"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if count == 1:
        return "standalone claim in manual; exact-answer scope"
    return "contiguous claims in same manual parent chunk; lead instruction followed by reason, consequence, detail, or step"


# 函数说明: 根据上游输入构建下游需要的结构化记录。
def build_relations(manual_dir):
    """说明：把上游原始数据转换为下游需要的结构化结果。"""
    parents = read_jsonl(manual_dir / "clean_parent_chunks.jsonl")
    claims = read_jsonl(manual_dir / "clean_official_claims.jsonl")
    claims_by_id = {c["claim_id"]: c for c in claims}
    claims_by_parent = defaultdict(list)
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for c in claims:
        claims_by_parent[c.get("parent_chunk_id")].append(c)

    product = claims[0].get("product") if claims else manual_dir.name.replace("手册", "")
    doc_id = claims[0].get("doc_id") if claims else manual_dir.name

    topic_ids = OrderedDict()
    relations = []
    rg_index = 1

    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for parent in parents:
        parent_claims = []
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for cid in parent.get("child_claim_ids") or []:
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if cid in claims_by_id:
                parent_claims.append(claims_by_id[cid])
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not parent_claims:
            parent_claims = claims_by_parent.get(parent.get("parent_chunk_id"), [])
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not parent_claims:
            continue

        topic = choose_relation_topic(parent, parent_claims, product)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if topic not in topic_ids:
            topic_ids[topic] = "{0}_topic_{1:03d}".format(doc_id, len(topic_ids) + 1)

        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for title, group_claims in group_parent_claims(parent, parent_claims):
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if not group_claims:
                continue
            title = trim_title(title, fallback=parent.get("section") or product)
            relation_type = infer_relation_type(parent, group_claims, title)
            image_refs = unique_image_refs(group_claims)
            include_images = bool(image_refs)
            relation_strength = "strong" if len(group_claims) > 1 else "standalone"
            record = {
                "type": relation_type,
                "group": title,
                "parent_chunk_id": parent.get("parent_chunk_id"),
                "claim_ids": [c["claim_id"] for c in group_claims],
                "lead_claim_id": group_claims[0]["claim_id"],
                "relation_strength": relation_strength,
                "relation_confidence": "high",
                "human_verified": False,
                "rule_verified": True,
                "evidence": evidence_for(relation_type, len(group_claims)),
                "display_mode": "with_images" if include_images else "text_only",
                "answer_image_refs": image_refs,
                "answer_include_images": include_images,
                "image_selection_policy": "use_direct_group_image" if include_images else "do_not_inherit_parent_images",
                "source_group": "{0} - {1}".format(topic, title),
                "relation_group_id": "{0}_rg_{1:04d}".format(doc_id, rg_index),
                "group_title": title,
                "topic_group_id": topic_ids[topic],
                "topic_group": topic,
                "answer_scope": "expand_to_relation_group" if len(group_claims) > 1 else "exact_claim_only",
            }
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if title != topic:
                record["subtopic_group"] = title
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if include_images:
                record["image_evidence"] = "使用 claim.image_refs 中已绑定的直接图片，不继承父块图片。"
            relations.append(record)
            rg_index += 1

    return relations


# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def discover_manual_dirs(root):
    """说明：处理 discover_manual_dirs 这一步的核心逻辑，供主流程或其他函数复用。"""
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for child in sorted(root.iterdir(), key=lambda p: p.name):
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not child.is_dir():
            continue
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if (child / "clean_parent_chunks.jsonl").exists() and (child / "clean_official_claims.jsonl").exists():
            yield child


# 函数说明: 脚本主入口，负责参数解析和串联完整处理流程。
def main():
    """说明：命令行入口，负责解析参数并串联完整处理流程。"""
    parser = argparse.ArgumentParser(description="Build claim_relations.jsonl for cleaned manual directories.")
    parser.add_argument("--root", default="processed/pilot_cleaning_v2", help="Root directory containing manual folders.")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing claim_relations.jsonl files.")
    parser.add_argument("--dry-run", action="store_true", help="Print planned outputs without writing files.")
    args = parser.parse_args()

    root = Path(args.root)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not root.is_absolute():
        root = Path.cwd() / root

    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not root.exists():
        raise SystemExit("Root not found: {0}".format(root))

    summary = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for manual_dir in discover_manual_dirs(root):
        out_path = manual_dir / "claim_relations.jsonl"
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if out_path.exists() and not args.overwrite:
            summary.append((manual_dir.name, "skip_exists", 0, str(out_path)))
            continue
        relations = build_relations(manual_dir)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not args.dry_run:
            write_jsonl(out_path, relations)
        summary.append((manual_dir.name, "dry_run" if args.dry_run else "written", len(relations), str(out_path)))

    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for name, status, count, out in summary:
        print("{0}\t{1}\t{2}\t{3}".format(status, count, name, out))


# 主入口：直接运行本文件时从这里开始执行。
if __name__ == "__main__":
    main()
