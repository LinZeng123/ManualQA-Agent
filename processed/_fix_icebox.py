# -*- coding: utf-8 -*-
"""
脚本说明：冰箱手册专项修复脚本，修正 claim 文本与关系组的已知问题。

代码流程：
- 输入冰箱手册 claims 和 relations。
- 定点替换已知错误 claim 或关系组字段。
- 输出修复后的冰箱知识库文件。
- 只处理冰箱专项问题，不要扩大到其他手册。

说明：本文件已补充中文注释，重点解释数据流、关键规则和主入口；业务逻辑保持不变。
"""
import json, os, shutil, io
# 全局配置：DIR 是后续流程复用的常量。
DIR = r'D:\Users\15415\Desktop\电赛\agent3\processed\pilot_cleaning_v2\冰箱手册'
# 全局配置：CL 是后续流程复用的常量。
CL = os.path.join(DIR, 'clean_official_claims.jsonl')
# 全局配置：RL 是后续流程复用的常量。
RL = os.path.join(DIR, 'claim_relations.jsonl')
# 全局配置：BK 是后续流程复用的常量。
BK = os.path.join(DIR, '_audit_fix_backup')
os.makedirs(BK, exist_ok=True)
shutil.copy2(CL, os.path.join(BK, 'clean_official_claims.jsonl'))
shutil.copy2(RL, os.path.join(BK, 'claim_relations.jsonl'))

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def read(f):
    """说明：处理 read 这一步的核心逻辑，供主流程或其他函数复用。"""
    rows = []
    # 循环说明: 遍历当前集合，对每个元素执行相同处理。
    for l in open(f, encoding='utf-8-sig'):
        l = l.rstrip('\n')
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if l.strip():
            rows.append(json.loads(l))
    return rows

# 函数说明: 完成当前脚本中的一个独立处理步骤，供主流程调用。
def write(f, rows):
    """说明：处理 write 这一步的核心逻辑，供主流程或其他函数复用。"""
    # 文件说明: 使用上下文管理器读写文件，确保资源及时关闭。
    with open(f, 'w', encoding='utf-8-sig') as fh:
        # 循环说明: 遍历当前集合，对每个元素执行相同处理。
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + '\n')

# claim 修复表：按 claim_id 记录旧文本片段和新文本。
CFIX = {
    'Manual17_c_0242': ('务必拔下电源插头或关闭家中总开关。',
                        '清洁前 务必拔下电源插头或关闭家中总开关。'),
    'Manual17_c_0110': ('本冰箱冰柜使用前必须按照安装说明正确安装与放置。',
                        '注意事项 本冰箱冰柜使用前必须按照安装说明正确安装与放置。'),
    'Manual17_c_0124': ('请勿拆卸、维修或改装本电器，可能引发火灾或异常运行，导致受伤。',
                        '重要安全说明 请勿拆卸、维修或改装本电器，可能引发火灾或异常运行，导致受伤。'),
}
claims = read(CL)
log = io.StringIO()
cfixed = 0
# 循环说明: 遍历当前集合，对每个元素执行相同处理。
for c in claims:
    cid = c.get('claim_id')
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if cid in CFIX:
        old, new = CFIX[cid]
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if c.get('clean_text') == old:
            c['clean_text'] = new
            # --------------------------------------------------------------- 输入输出工具
            rt = c.get('retrieval_text', '')
            if rt.endswith(old):
                c['retrieval_text'] = rt[:-len(old)] + new
            # 条件说明: 根据当前数据状态选择不同处理分支。
            elif old in rt:
                c['retrieval_text'] = rt.replace(old, new)
            cfixed += 1
            log.write('claim %s 修复 OK -> %s\n' % (cid, new[:30]))
        else:
            log.write('claim %s 跳过(当前文本不等于预期old=%r, 实际=%r)\n' % (cid, old[:20], c.get('clean_text', '')[:20]))
write(CL, claims)

# --------------------------------------------------------------- 输入输出工具
GSYNC = {
    'Manual17_rg_0045': ('本冰箱冰柜使用前必须按照安装说明正确安装与放置。',
                         '注意事项 本冰箱冰柜使用前必须按照安装说明正确安装与放置。', True),
    'Manual17_rg_0096': ('请勿拆卸、维修或改装本电器，可能引发火灾或异常运行，导致受伤。',
                         '重要安全说明 请勿拆卸、维修或改装本电器，可能引发火灾或异常运行，导致受伤。', True),
    'Manual17_rg_0077': ('务必拔下电源插头或关闭家中总开关。',
                         '清洁前 务必拔下电源插头或关闭家中总开关。', False),  # 同步 source_group 尾部旧 claim 文本，同时保留前面的主题前缀。
}
rels = read(RL)
gfixed = 0
# 循环说明: 遍历当前集合，对每个元素执行相同处理。
for g in rels:
    gid = g.get('relation_group_id')
    # 条件说明: 根据当前数据状态选择不同处理分支。
    if gid in GSYNC:
        old, new, sync_title = GSYNC[gid]
        # 条件说明: 根据当前数据状态选择不同处理分支。
        if sync_title:
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if g.get('group') == old: g['group'] = new
            # 条件说明: 根据当前数据状态选择不同处理分支。
            if g.get('group_title') == old: g['group_title'] = new
        # 同步 source_group 尾部旧 claim 文本，同时保留前面的主题前缀。
        sg = g.get('source_group', '')
        if sg.endswith(old):
            g['source_group'] = sg[:-len(old)] + new
        gfixed += 1
        log.write('group %s 同步 OK (sync_title=%s)\n' % (gid, sync_title))
write(RL, rels)

log.write('\n汇总: claim修复=%d, group同步=%d\n' % (cfixed, gfixed))
log.write('备份: %s\n' % BK)
open(r'D:\Users\15415\Desktop\电赛\agent3\processed\_fixlog.txt', 'w', encoding='utf-8').write(log.getvalue())
print('done cfixed=%d gfixed=%d' % (cfixed, gfixed))
