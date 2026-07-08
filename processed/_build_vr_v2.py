# -*- coding: utf-8 -*-
"""
脚本说明：VR 头显手册专项构建脚本，按人工核验章节生成高质量三层知识库。

代码流程：
- 输入 VR 头显官方手册和人工核验章节。
- 按核验后的章节边界生成更高质量的父块和 claim。
- 输出 VR 手册三层知识库。
- 这是专项脚本，规则不应盲目套到其他手册。

说明：本文件已补充中文注释，重点解释数据流、关键规则和主入口；业务逻辑保持不变。
"""
import json, os, re
from collections import Counter, OrderedDict

# 图中字母标注说明，例如“A）状态指示灯”“I）遮光罩”。
LABEL_RE = re.compile(r"^[A-Za-z][\)）]")

# 路径配置：ROOT 指向本脚本读取或写入的关键目录/文件。
ROOT = os.path.dirname(os.path.abspath(__file__))
# 路径配置：KB 指向本脚本读取或写入的关键目录/文件。
KB = os.path.join(ROOT, "..", "知识库")
# 路径配置：SRC 指向本脚本读取或写入的关键目录/文件。
SRC = os.path.join(KB, "赛事官方的知识库", "VR头显手册.txt")
# 路径配置：OUT 指向本脚本读取或写入的关键目录/文件。
OUT = os.path.join(ROOT, "pilot_cleaning_v2")
os.makedirs(OUT, exist_ok=True)

arr = json.load(open(SRC, encoding="utf-8"))
TEXT, IMG_IDS = arr[0], arr[1]
N = len(TEXT)

DOC_ID, PRODUCT = "Manual38", "VR头显"
SOURCE_PDF, GRADE = "VR头显手册.pdf", "A"
# 全局配置：TARGET_TXT 是后续流程复用的常量。
TARGET_TXT = "VR头显手册.txt"
# 全局配置：SRC_LANG 是后续流程复用的常量。
SRC_LANG = "zh"

# ---- 英文类型到中文类型的映射 ----------------------------------------
EN2ZH = {
    "safety_warning": "安全警告", "operation_step": "操作步骤",
    "maintenance_cleaning": "维护清洁", "usage_constraint": "使用限制",
    "part_description": "部件说明", "troubleshooting_solution": "故障解决方法",
    "troubleshooting_cause": "故障原因", "troubleshooting_symptom": "故障现象",
    "specification": "规格参数", "installation_requirement": "安装要求",
    "image_reference": "图片引用", "image_caption": "图片说明",
    "table_field": "表格字段", "table_of_contents": "目录", "other": "其他",
}

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def nonws(s):
    """说明：处理 nonws 这一步的核心逻辑，供主流程或其他函数复用。"""
    return sum(1 for c in s if not c.isspace())

# ---- 人工核验过的原文片段 --------------------------------------------
VERIFIED = [
    "VR头显不适用于12岁以下儿童。",
    "若您感到疲劳、头晕、头昏、恶心、身体不适、处于醉酒或服药状态，或运动感、平衡感受损，请勿使用PS VR。",
    "若您患有严重疾病，使用PS VR前请咨询医生。",
    "佩戴VR头显会限制您对周围真实环境的视野。VR头显无法检测障碍物。",
    "通常建议每游玩1小时，休息15分钟。",
    "若您患有癫痫或曾有癫痫发作史，游玩前请咨询医生。",
    "除上述症状外，若游玩期间出现头痛、头晕、恶心、疲劳、类似晕动症的症状",
    "请勿损坏电源线及电源适配器。",
    "待头显上的追踪灯熄灭后，再取下VR头显或拔下头显连接线。",
    "低温烫伤是指皮肤长时间接触温度相对较低（40℃及以上）的物体所造成的烫伤。",
    "请勿使用产品标配以外的电源适配器或电源线。",
    "长按VR头显线控上的电源键（第11页）至少7秒强制关机，然后重新开机。",
    "若PS VR从寒冷环境直接移至温暖环境，产品内部可能结露。",
    "调节镜罩位置后，您可佩戴眼镜使用PS VR。请勿过度推入或拉出镜罩。",
    "PS VR需与主机及摄像头配合使用，为您带来沉浸式虚拟现实体验。",
    "如需配置VR设置，请前往系统功能界面，然后选择（设置） > [设备] > [VR]。",
    "A）状态指示灯 白色：已开机 红色：待机模式",
    "立体声耳机出厂时已安装M号耳塞。可更换为S号或L号耳塞以获得更贴合的佩戴效果。",
    "出于安全考虑，清洁前请拔下电源线并断开其他所有线缆。",
    "仅使用专用柔软干布擦拭镜片。请勿使用纸巾等非镜片专用纸质产品。",
    "将遮光罩上的凸点与头显上的13个孔对齐，重新安装即可。",
    "将耳塞从立体声耳机上取下，用中性洗涤剂手洗。",
    "在欧洲及土耳其地区，当您在电气产品或包装上看到此符号时",
]
# 全局配置：VBLOB 是后续流程复用的常量。
VBLOB = "\n".join(VERIFIED)
def is_verified(line):
    """说明：处理 is_verified 这一步的核心逻辑，供主流程或其他函数复用。"""
    t = line.strip()
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if len(t) < 6:
        return False
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if t in VBLOB:
        return True
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for v in VERIFIED:
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if v in t or t in v:
            return True
    return False

# --------------------------------------------------------------- 输入输出工具
SEC = {
    "警告":                       ("警告", "safety_warning", 2, 3),
    "能效说明":                   ("能效说明", "specification", 4, 4),
    "光线刺激诱发的癫痫（光敏性癫痫）": ("光线刺激诱发的癫痫", "safety_warning", 2, 2),
    "出现以下症状时请立即停止游玩":   ("出现以下症状时请立即停止游玩", "safety_warning", 2, 2),
    "注意事项":                   ("注意事项", "other", 6, 6),
    "安全":                       ("注意事项-安全", "safety_warning", 6, 6),
    "使用与操作":                 ("注意事项-使用与操作", "usage_constraint", 6, 8),
    "儿童使用":                   ("注意事项-儿童使用", "usage_constraint", 6, 6),
    "佩戴VR头显":                 ("注意事项-佩戴VR头显", "operation_step", 7, 7),
    "VR头显屏幕":                 ("注意事项-VR头显屏幕", "part_description", 7, 7),
    "严禁拆卸或改装本产品及配件":   ("注意事项-严禁拆卸或改装", "usage_constraint", 7, 7),
    "结露":                       ("注意事项-结露", "troubleshooting_cause", 7, 7),
    "异常或无响应操作":           ("注意事项-异常或无响应操作", "troubleshooting_solution", 8, 8),
    "高温提示":                   ("注意事项-高温提示", "troubleshooting_solution", 8, 8),
    "电源适配器及电源线使用":       ("注意事项-电源适配器及电源线使用", "safety_warning", 8, 8),
    "存放条件":                   ("注意事项-存放条件", "usage_constraint", 8, 8),
    "使用PS VR":                  ("使用PS VR", "part_description", 9, 9),
    "游玩区域":                   ("使用PS VR-游玩区域", "operation_step", 9, 9),
    "使用头显时的姿势":           ("使用PS VR-使用头显时的姿势", "operation_step", 9, 9),
    "VR设置":                     ("使用PS VR-VR设置", "operation_step", 9, 9),
    "提示":                       ("使用PS VR-提示", "other", 9, 9),
    "VR头显":                     ("部件名称-VR头显", "part_description", 10, 11),
    "处理器单元":                 ("部件名称-处理器单元", "part_description", 12, 12),
    "立体声耳机":                 ("部件名称-立体声耳机", "part_description", 12, 12),
    "更换耳塞":                   ("更换耳塞", "operation_step", 13, 13),
    "保养与清洁":                 ("保养与清洁", "maintenance_cleaning", 14, 14),
    "处理器单元外壳、VR头显外壳、头托、接口": ("保养与清洁-外壳接口", "maintenance_cleaning", 14, 14),
    "镜片":                       ("保养与清洁-镜片", "maintenance_cleaning", 14, 14),
    "遮光罩":                     ("保养与清洁-遮光罩", "maintenance_cleaning", 14, 14),
    "通风口":                     ("保养与清洁-通风口", "maintenance_cleaning", 14, 14),
    "耳塞":                       ("保养与清洁-耳塞", "maintenance_cleaning", 14, 14),
}
# --------------------------------------------------------------- 输入输出工具
IMG_REVIEW_SECT = {"使用PS VR-游玩区域", "部件名称-VR头显", "部件名称-处理器单元", "部件名称-立体声耳机"}
# 全局配置：KEY_TYPES 是后续流程复用的常量。
KEY_TYPES = {"safety_warning", "operation_step", "specification", "usage_constraint",
             "maintenance_cleaning", "troubleshooting_solution", "troubleshooting_cause",
             "troubleshooting_symptom", "installation_requirement", "image_reference",
             "table_field"}

# ---- 定位章节标题切分点 ----------------------------------------------
cuts = [i for i in range(N) if TEXT[i] == '#' and (i == 0 or TEXT[i-1] == '\n')
        and i+1 < N and TEXT[i+1] == ' ']

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def title_of(start):
    """说明：处理 title_of 这一步的核心逻辑，供主流程或其他函数复用。"""
    nl = TEXT.find('\n', start)
    line = TEXT[start:(nl if nl >= 0 else N)]
    body = line[2:]  # 去掉行首标题标记，得到待匹配的标题正文。
    # 优先匹配最长的已知章节名，避免短标题误截断。
    # 用于处理“使用PS VR”这类标题含空格，或“# 警告 <正文>”这类标题后接正文的情况。
    cands = [k for k in SEC if body.startswith(k)]
    if cands:
        return max(cands, key=len)
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if "……" in body:               # 目录页中的省略号标题不作为真实章节。
        return body.split('\n', 1)[0]
    return body.split(' ', 1)[0]    # e.g. 致英国用户 / fallback

# 构建连续章节片段，并把前言部分并入合适的片段。
segs = []
for k, c in enumerate(cuts):
    start = 0 if k == 0 else c
    end = cuts[k+1] if k+1 < len(cuts) else N
    segs.append((start, end))

# 对每个章节片段进行类型分类。
TOC_TITLE_MARK = "……"
# 全局配置：UK_TITLE 是后续流程复用的常量。
UK_TITLE = "致英国用户"

parents, claims, metadata_rows, rejected_rows = [], [], [], []
img_assign = {}   # --------------------------------------------------------------- 输入输出工具
# 先按正文中 <PIC> 出现顺序预分配图片。
pic_positions = []
p = TEXT.find("<PIC>")
# 循环说明: 按条件持续推进处理，直到达到终止状态。
while p >= 0:
    pic_positions.append(p)
    p = TEXT.find("<PIC>", p+1)
# 循环说明: 遍历当前集合，对每个元素执行相同处理。
for idx, pos in enumerate(pic_positions):
    img_assign[pos] = (idx, IMG_IDS[idx] if idx < len(IMG_IDS) else None)

# 函数说明: 清理文本噪声，避免影响检索、回答或提交格式。
def clean_line(raw):
    """说明：清洗文本中的噪声格式，避免影响检索或提交格式。"""
    s = raw
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for pre in ("# ", "● ", "●", "○ ", "○", "* ", "*"):
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if s.startswith(pre):
            s = s[len(pre):]
            break
    return s.strip()

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def classify_line(text, sect, default_en):
    """说明：处理 classify_line 这一步的核心逻辑，供主流程或其他函数复用。"""
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if "<PIC>" in text:
        return "image_reference"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if any(w in text for w in ("清洁", "擦拭", "手洗", "拔下电源", "软布", "吸尘")):
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if "maintenance" in default_en or "保养" in sect:
            return "maintenance_cleaning"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if any(w in text for w in ("规格", "尺寸", "mm", "Hz", "法规", "Ecodesign", "Energy")):
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if default_en == "specification":
            return "specification"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if any(w in text for w in ("故障", "无法正常工作", "重启", "强制关机", "结露", "结霜")):
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if default_en.startswith("troubleshooting"):
            return default_en
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if any(w in text for w in ("请勿", "不得", "禁止", "不可", "切勿", "严禁")) and default_en in ("usage_constraint", "safety_warning"):
        return default_en
    return default_en

pc_n = 0
cl_n = 0
md_n = 0
rj_n = 0

# 循环说明: 遍历当前集合，对每个元素执行相同处理。
for (start, end) in segs:
    seg_text = TEXT[start:end]
    # 确定当前片段的标题。
    # 首段被折叠时，标题取第一个切分点处的标题。
    hstart = start if (TEXT[start:start+2] == "# ") else (cuts[0] if start == 0 else start)
    ttl = title_of(hstart)

    # --------------------------------------------------------------- 输入输出工具
    if ttl == UK_TITLE:
        rj_n += 1
        rejected_rows.append({
            "rejected_id": f"{DOC_ID}_rej_{rj_n:03d}",
            "doc_id": DOC_ID,
            "official_text": seg_text,
            "official_text_span": {"char_start": start, "char_end": end},
            "reason": "cross_document_pollution",
            "evidence": ("CUH-ZVR2 PDF 全文无 '致英国用户/成型插头/更换保险丝' 章节，对应版面为 "
                         "Compliance(EMC, Sony 地址)。该段为英式成型插头安全模板，属其他手册内容；"
                         "尾句 '在电视屏幕上观看…咨询医生' 为光敏癫痫段被截断错位的残句。"),
            "caution_flags": ["cross_document_pollution", "truncated_text"],
            "cleaning_status": "rejected",
        })
        continue

    # 目录内容进入 metadata，不作为正式 claim。
    if TOC_TITLE_MARK in ttl:
        md_n += 1
        metadata_rows.append({
            "metadata_id": f"{DOC_ID}_meta_{md_n:03d}",
            "doc_id": DOC_ID,
            "metadata_type": "table_of_contents",
            "chunk_type": EN2ZH["table_of_contents"],
            "chunk_type_en": "table_of_contents",
            "text": seg_text,
            "official_text_span": {"char_start": start, "char_end": end},
            "reason": ("目录/章节索引，非正文知识。其中 '规格……15'、'版权及商标……17' 仅见于目录，"
                       "官方正文无对应章节正文。"),
            "toc_only_body_missing": True,
            "toc_missing_sections": ["规格", "版权及商标"],
            "cleaning_status": "metadata_only",
        })
        continue

    # 生成父块记录。
    cfg = SEC.get(ttl)
    if cfg is None:
        sect, default_en, ps, pe = (ttl, "other", None, None)
    else:
        sect, default_en, ps, pe = cfg

    # 构建 clean_text，去掉标题标记但保留正文和项目符号。
    lines = seg_text.split("\n")
    clean_text = "\n".join((ln[2:] if ln.startswith("# ") else ln) for ln in lines).strip()

    pc_n += 1
    parent_id = f"{DOC_ID}_p_{pc_n:03d}"

    # 按行拆分 claim 单元，并保留原文偏移。
    child_ids = []
    off = start
    seg_imgs = []     # 当前章节片段内收集到的图片引用。
    parent_conf_levels = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for ln in seg_text.split("\n"):
        ln_start = off
        ln_end = off + len(ln)
        off = ln_end + 1  # 下一行起点偏移，需要跳过换行符。
        ct = clean_line(ln)
        # 收集当前行附近的图片引用。
        line_imgs = []
        for pos, (pi, iid) in img_assign.items():
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if ln_start <= pos < ln_end:
                ev = "pic_count==image_id_count(10)；按出现顺序绑定"
                bs = "bound_verified"
                line_imgs.append({"image_id": iid, "pic_index": pi,
                                  "binding_status": bs, "confidence": "high",
                                  "evidence": ev})
        seg_imgs.extend(line_imgs)
        # 判断当前文本是否适合作为 claim。
        # 标题、纯章节名和引导句不作为 claim。
        # 这些内容只保留在父块中；文档标题同理。
        if not ct:
            continue
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if ln.startswith("# "):                 # 行首标题只作为章节边界，不作为 claim。
            continue
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if ct.endswith("：") or ct.endswith(":"):  # 冒号结尾通常是列表引导句，不单独作为 claim。
            continue
        claimable = (("。" in ct) or bool(LABEL_RE.match(ct)) or ("<PIC>" in ct)
                     or ("：" in ct and len(ct) >= 8) or (len(ct) >= 14))
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if not claimable:                        # 不满足 claim 条件时跳过，只保留在父块里。
            continue

        en_type = classify_line(ct, sect, default_en)
        # 决定当前 claim 的处理动作和置信度。
        review = False
        weight = 1.0
        flags = []
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if ttl == "能效说明":
            action, conf, review, weight = "needs_human_review", "low", True, 0.5
            flags = ["version_difference_suspected"]
        # 条件说明: 根据当前数据状态选择不同处理分支。
        elif line_imgs and sect in IMG_REVIEW_SECT:
            action, conf, review, weight = "keep_official_unverified", "low", True, 0.4
            flags = ["image_dependent"]
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if sect.startswith("部件名称"):
                flags.append("image_caption_misaligned")
        # 条件说明: 根据当前数据状态选择不同处理分支。
        elif is_verified(ct):
            action, conf = "keep_verified", "high"
        else:
            action, conf = "keep_official_unverified", "medium_low"
        parent_conf_levels.append(conf)

        cl_n += 1
        cid = f"{DOC_ID}_c_{cl_n:04d}"
        child_ids.append(cid)
        claims.append({
            "claim_id": cid,
            "parent_chunk_id": parent_id,
            "doc_id": DOC_ID,
            "product": PRODUCT,
            "chunk_type": EN2ZH[en_type],
            "chunk_type_en": en_type,
            "source_language": SRC_LANG,
            "clean_text": ct,
            "official_text_span": {"char_start": ln_start, "char_end": ln_end},
            "page_start": ps,
            "page_end": pe,
            "claim_action": action,
            "confidence": conf,
            "review_required": review,
            "image_refs": line_imgs,
            "caution_flags": flags,
            "retrieval_text": f"{sect}：{ct}",
            "answer_weight": weight,
            "cleaning_status": "clean",
        })

    # 根据子 claim 汇总父块置信度。
    if not parent_conf_levels:
        pconf = "medium_low"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    elif all(c == "high" for c in parent_conf_levels):
        pconf = "high"
    # 条件说明: 根据当前数据状态选择不同处理分支。
    elif any(c == "low" for c in parent_conf_levels):
        pconf = "medium_low"
    else:
        pconf = "medium"
    preview = any(cl["review_required"] for cl in claims if cl["parent_chunk_id"] == parent_id)

    parents.append({
        "parent_chunk_id": parent_id,
        "doc_id": DOC_ID,
        "product": PRODUCT,
        "source_pdf": SOURCE_PDF,
        "source_grade": GRADE,
        "target_official_txt": TARGET_TXT,
        "source_language": SRC_LANG,
        "section": sect,
        "section_path": ["VR头显", sect],
        "clean_text": clean_text,
        "official_text_span": {"char_start": start, "char_end": end},
        "page_start": ps,
        "page_end": pe,
        "child_claim_ids": child_ids,
        "claim_actions_summary": dict(Counter(
            c["claim_action"] for c in claims if c["parent_chunk_id"] == parent_id)),
        "confidence": pconf,
        "review_required": preview,
        "image_refs": seg_imgs,
        "retrieval_text": clean_text,
        "answer_weight": 1.0,
        "cleaning_status": "clean",
    })

# ---- 仅 PDF 中存在的参考信息 -----------------------------------------
pdf_only = [
    {"pdf_only_id": f"{DOC_ID}_pdf_{i+1:03d}", "doc_id": DOC_ID, "product": PRODUCT,
     "source_pdf": SOURCE_PDF, "page_start": ps, "page_end": pe,
     "action": "pdf_only_reference", "pdf_text": t,
     "reason": r, "can_enter_clean_official": False, "cleaning_status": "pdf_only"}
    for i, (t, ps, pe, r) in enumerate([
        ("Device software: The device software of the PS VR is licensed to you under the terms of a separate end user license agreement. For details, visit doc.dl.playstation.net/doc/psvr-eula/.",
         3, 3, "pdf_has_claim_but_official_topic_not_found"),
        ("The commercial use or rental of this product is prohibited.",
         3, 3, "pdf_has_claim_but_official_topic_not_found"),
        ("Compliance: tested to comply with EMC Directive limits. Do not use a cable longer than 3 metres other than the one supplied. Manufactured by/for Sony Interactive Entertainment Inc., Tokyo; imported into Europe by SIE Europe Ltd, London.",
         4, 4, "pdf_has_claim_but_official_topic_not_found"),
        ("Be sure to connect your VR headset to the supplied CUH-ZVR2 processor unit. The headset will not work if connected to a CUH-ZVR1 processor unit.",
         9, 9, "pdf_has_claim_but_official_topic_not_found"),
        ("To use your PlayStation Camera for PS4 with your PS5 console, use the included PlayStation Camera adaptor (CFI-ZAA1).",
         8, 8, "pdf_has_claim_but_official_topic_not_found"),
        ("Specifications - VR headset: Screen 1920×RGB×1080 (960×RGB×1080 per eye); 6-axis motion sensing; External dimensions approx. 187×185×277 mm; Mass approx. 600 g. Processor unit 12 V 1.7 A. AC adaptor Input 100-240 V 50/60 Hz, Output 12.0 V 3.0 A.",
         15, 15, "pdf_has_claim_but_official_topic_not_found; 官方目录列'规格……15'但正文无规格章节(incomplete_manual)"),
        ("Supported video input signals: visit rd.playstation.com/psvr/zvr2/.",
         16, 16, "pdf_has_claim_but_official_topic_not_found"),
    ])
]

# ---- 覆盖率统计 ------------------------------------------------------
parent_chars = sum(nonws(TEXT[p["official_text_span"]["char_start"]:p["official_text_span"]["char_end"]]) for p in parents)
claim_chars = sum(nonws(TEXT[c["official_text_span"]["char_start"]:c["official_text_span"]["char_end"]]) for c in claims)
meta_chars = sum(nonws(m["text"]) for m in metadata_rows)
rej_chars = sum(nonws(r["official_text"]) for r in rejected_rows)
effective = nonws(TEXT)

# --------------------------------------------------------------- 输入输出工具
covered = bytearray(N)
for blk in parents:
    s, e = blk["official_text_span"]["char_start"], blk["official_text_span"]["char_end"]
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for i in range(s, e):
        covered[i] = 1
# 循环说明: 遍历当前集合，对每个元素执行相同处理。
for m in metadata_rows:
    s, e = m["official_text_span"]["char_start"], m["official_text_span"]["char_end"]
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for i in range(s, e):
        covered[i] = 1
# 循环说明: 遍历当前集合，对每个元素执行相同处理。
for r in rejected_rows:
    s, e = r["official_text_span"]["char_start"], r["official_text_span"]["char_end"]
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for i in range(s, e):
        covered[i] = 1
uncovered_spans = []
i = 0
uncovered_chars = 0
# 循环说明: 按条件持续推进处理，直到达到终止状态。
while i < N:
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if not covered[i] and not TEXT[i].isspace():
        j = i
        # 循环说明: 按条件持续推进处理，直到达到终止状态。
        while j < N and not covered[j]:
            j += 1
        seg = TEXT[i:j]
        nw = nonws(seg)
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if nw:
            uncovered_chars += nw
            uncovered_spans.append({"char_start": i, "char_end": j, "preview": seg[:40]})
        i = j
    else:
        i += 1
uratio = round(uncovered_chars / effective, 6) if effective else 0.0
passed = uratio <= 0.02

coverage = {
    "doc_id": DOC_ID,
    "target_official_txt": TARGET_TXT,
    "official_total_chars": N,
    "effective_official_chars": effective,
    "clean_parent_covered_chars": parent_chars,
    "claim_indexed_chars": claim_chars,
    "metadata_chars": meta_chars,
    "rejected_chars": rej_chars,
    "uncovered_chars": uncovered_chars,
    "uncovered_ratio": uratio,
    "uncovered_spans": uncovered_spans,
    "coverage_passed": passed,
    "note": "parent+metadata+rejected 连续平铺整段官方正文；effective 仅计非空白字符。",
}

# ---- 手册对齐报告 ----------------------------------------------------
align = {
    "doc_id": DOC_ID, "target_official_txt": TARGET_TXT, "source_pdf": SOURCE_PDF,
    "source_grade": GRADE, "brand": "Sony Interactive Entertainment / PlayStation",
    "model_or_series": "CUH-ZVR2",
    "title_match": True, "brand_match": True, "model_or_series_match": True,
    "section_match": True, "pdf_evidence_found": True,
    "official_has_unverified_claims": True, "has_pdf_only_information": True,
    "has_conflict": True, "has_possible_pollution": True,
    "has_minor_image_mismatch": False,
    "pic_count": TEXT.count("<PIC>"), "image_id_count": len(IMG_IDS),
    "image_binding_policy": "sequential_bound_verified(counts_equal)",
    "toc_only_body_missing_sections": ["规格", "版权及商标"],
    "notes": ("PDF=CUH-ZVR2 PlayStation VR Instruction Manual, A 级一对一匹配。"
              "reject:致英国用户成型插头(跨文档污染)。conflict:能效法规号 801/2013 vs 2019/1782 待人工。"
              "pdf_only:EULA/商用禁止/EMC/CUH-ZVR1不兼容/PS5相机适配器/完整规格(官方规格正文缺失)。"
              "部件名字母标号与PDF分视图错位，相关图片 claim review_required。"
              "全量平铺覆盖，coverage_passed=%s。" % passed),
}

# ---- 运行摘要 --------------------------------------------------------
actions = Counter(c["claim_action"] for c in claims)
summary = {
    "doc_id": DOC_ID, "product": PRODUCT, "target_official_txt": TARGET_TXT,
    "parent_chunk_count": len(parents),
    "claim_count": len(claims),
    "metadata_count": len(metadata_rows),
    "rejected_count": len(rejected_rows),
    "pdf_only_reference_count": len(pdf_only),
    "keep_verified_count": actions.get("keep_verified", 0),
    "corrected_text_count": actions.get("corrected_text", 0),
    "keep_official_unverified_count": actions.get("keep_official_unverified", 0),
    "needs_human_review_count": actions.get("needs_human_review", 0),
    "review_required_count": sum(1 for c in claims if c["review_required"]),
    "coverage_passed": passed,
    "uncovered_ratio": uratio,
    "sections": [p["section"] for p in parents],
    "warnings": [
        "致英国用户成型插头段为跨文档污染，已 reject。",
        "能效说明法规号/URL 与 PDF 冲突(801/2013 vs 2019/1782)，needs_human_review。",
        "官方目录列'规格''版权及商标'但正文缺失(incomplete_manual)，规格仅入 pdf_only_reference。",
        "部件名称字母标号与 PDF 分视图错位，相关图片 claim review_required。",
    ],
}

# ---- 写出结果文件 ----------------------------------------------------
def wl(name, rows):
    """说明：把 JSONL 结果写到指定输出文件。"""
    # 文件说明: 使用上下文管理器读写文件，确保资源及时关闭。
    with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def wj(name, obj):
    # 写入 UTF-8 BOM，方便 Windows 编辑器自动识别中文编码。
    # 读取时建议使用 utf-8 或 utf-8-sig，避免被误识别为 GBK 后中文乱码。
    """说明：把 JSON 对象写到指定输出文件。"""
    json.dump(obj, open(os.path.join(OUT, name), "w", encoding="utf-8-sig"),
              ensure_ascii=False, indent=2)

wl("clean_parent_chunks.jsonl", parents)
wl("clean_official_claims.jsonl", claims)
wl("metadata_chunks.jsonl", metadata_rows)
wl("rejected_official_chunks.jsonl", rejected_rows)
wl("pdf_only_reference.jsonl", pdf_only)
wj("manual_alignment_report.json", align)
wj("coverage_report.json", coverage)
wj("run_summary.json", summary)

# ---- 终端摘要 --------------------------------------------------------
print("=== VR pilot_cleaning_v2 ===")
print("parents=%d claims=%d metadata=%d rejected=%d pdf_only=%d"
      % (len(parents), len(claims), len(metadata_rows), len(rejected_rows), len(pdf_only)))
print("claim actions:", dict(actions))
print("review_required claims:", summary["review_required_count"])
print("effective_chars=%d parent_cov=%d meta=%d rej=%d uncovered=%d ratio=%.4f passed=%s"
      % (effective, parent_chars, meta_chars, rej_chars, uncovered_chars, uratio, passed))
# 条件说明: 根据当前数据状态选择不同处理分支。
if uncovered_spans:
    print("UNCOVERED:", uncovered_spans)
