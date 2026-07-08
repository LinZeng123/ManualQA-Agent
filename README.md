# 智能问答系统 — 源码与运行说明

本系统针对竞赛题目（产品说明书问答 + 电商客服问答）生成提交答案。整体分两部分：

- **A. 知识库构建管线**：把官方原始说明书清洗为「父块 / claim / relation」三层结构，做图片对齐，最终汇总成统一检索索引 `unified_index.jsonl`。
- **B. 检索 + 作答运行管线**：基于统一索引做检索（BM25 + 路由），再由大模型作答并回填配图标记，产出提交文件。

> 本次提交的最终结果文件：`提交案例/submission_real_last_service_picid_standard_oneline.csv`。
> 已构建好的索引 `processed/pilot_cleaning_v2/_unified_index/unified_index.jsonl` 已随包附带，**可直接运行 B 部分复现提交，无需重建知识库**。

---

## 运行环境

- **Python 3.8+**
- **无第三方依赖**：全部使用 Python 标准库（`urllib`/`csv`/`json`/`re` 等），无需 `pip install`。
- 调用大模型需要 **DashScope（阿里云百炼）API Key**（`qwen3.7-max`）。

---

## A. 知识库构建管线（如何从原始手册生成检索索引）

原始输入：`知识库/赛事官方的知识库/*.txt`（官方说明书纯文本）、`知识库/赛事官方的知识库/插图/`（官方插图）、`知识库/manual_origin_qc_config.json`（手册清单与配置）。

数据流与对应代码：

| 阶段 | 代码 | 作用 | 产物（落在 `processed/pilot_cleaning_v2/<手册>/`）|
|---|---|---|---|
| 1. 结构化清洗 | `processed/_build_all.py`、`_build_generic.py`（通用，仅官方 txt）、`_build_vr_v2.py`（VR 手册，经 PDF 交叉核验）、`_fix_icebox.py`（冰箱手册修订）| 把整本手册切成**父块**全覆盖，并抽取**claim**（最小事实单元）；标题/引导句只入父块不做 claim；目录入 metadata | `clean_parent_chunks.jsonl`、`clean_official_claims.jsonl` |
| 2. 关系组装 | `Knowlege_module/scripts/build_claim_relations.py` | 把同一小节内连续的操作/定义/安全类 claim 组成 **relation**（作答组织单元、配图归属单元）| `claim_relations.jsonl` |
| 3. 图片对齐 | `scripts/apply_pilot_image_alignment.py`、`apply_zh_image_alignment.py`、`apply_english_image_catalog_and_confirmed_alignment.py`、`apply_manual09_pilot_image_alignment.py`、`zh_image_alignment_prepare.py` | 把官方插图编入图片目录，并按位置绑定到对应 relation/topic（内部代号 ↔ 官方命名）| `official_image_catalog.jsonl` + 各记录的 `image_ids` |
| 4. 汇总索引 | `scripts/build_unified_index.py` | 把上面所有层（topic / parent / relation / claim / image）汇总成一个统一检索索引 | `_unified_index/unified_index.jsonl` |

> 说明：清洗为**纯规则**实现（正则 + 标准库，无 LLM、无外部框架），可复现。该管线按手册分阶段构建（含个别手册的专门处理脚本，如 VR/冰箱/Manual09），并非单条命令一键完成；各脚本的具体参数见脚本内 `argparse`/`--help`。**为便于验证，已构建好的 `unified_index.jsonl` 随包附带**，官方可直接进入 B 部分。

---

## B. 检索 + 作答运行管线（生成提交文件）

### 1) 核心代码

- `scripts/chat_api.py`
  - `UnifiedRetriever`：**检索方法**——BM25 检索、题目路由（产品词/题目映射表/全局投票）、相关记录扩展。
  - `QwenAnswerClient`：大模型客户端（rerank 重排选出真正回答问题的 relation；作答）。
  - `ChatEngine`：把检索结果交给大模型作答，回填 `<PIC>` 配图标记与图片 ID。
- `scripts/build_submission.py`：主程序，遍历题目逐题作答并写出提交文件。

### 2) 配置 API Key（三选一）

1. 编辑 `config/rag_api_config.json`，填入 `"api_key"`；或
2. 设环境变量 `DASHSCOPE_API_KEY=sk-xxxx`；或
3. 运行时加 `--api-key sk-xxxx`。

> 出于安全，本包内 `config/rag_api_config.json` 的 `api_key` 为占位符，请填入有效 Key 后运行。

### 3) 运行（在 `源码/` 目录下执行，脚本用相对路径，须以本目录为工作目录）

```bash
python scripts/build_submission.py --out 提交案例/submission_real_last_service_picid_standard.csv
```

遍历 `提交案例/submission_example.csv` 中的全部题目 id，逐题作答。客服题（id ≤ 63）由大模型按客服话术作答；产品题（id > 63）经检索后作答并配图。约需数十分钟。

**产物（写到 `--out` 同目录）：**
- `..._oneline.csv` —— 单行版，**最终提交用此文件**
- `....csv` —— 主提交文件（`id,ret`）
- `..._detail.csv`、`..._report.json` —— 明细与统计

**常用参数：** `--only-ids 70,96`（指定题）、`--limit N`（前 N 题）、`--oneline-from <csv>`（仅转单行，不调 API）。

---

## C. 按输入自动路由（文本 / 图片）

竞赛题目均为文本输入，图片是**输出**（答案引用手册插图 ID）。系统提供一个统一入口 `scripts/answer.py`，**按输入自动选择路径**，文本主链路完全不变：

- **纯文本问题 → 文本分支**：直接由 `qwen3.7-max` 检索说明书并作答（与 `build_submission.py` 产品题同一条路）。
- **带图片的问题 → 多模态分支**：先用视觉模型 `qwen-vl-max` "看图"识别产品并描述，再以「产品名 + 用户问题」检索说明书，**最终答案仍由 `qwen3.7-max`** 结合说明书生成。视觉模型只负责"把图变成文字理解"。

两条路共用同一个检索器与作答引擎，最终答案都由文本模型 `qwen3.7-max` 写出。

运行示例：

```bash
# 文本问题(自动走 qwen3.7-max 文本分支)
python scripts/answer.py --question "如何清洁空气净化器的滤网？"
# 图片问题(自动走多模态: qwen-vl 识别 + qwen3.7-max 作答)
python scripts/answer.py --image 某张图.png --question "这个遥控器怎么装电池？"
```

> 另有 `scripts/answer_with_image.py` 为图片分支的独立脚本（`--describe-only` 可只描述不检索）。需要 `config.vl_model`（默认 `qwen-vl-max`）。更高精度的「以图搜图」（输入图与 2608 张官方插图做图像向量相似检索、精确定位图号）为可选扩展，需离线计算图像向量，当前未内置。

---

## D. RESTful `/chat` 接口（官方线上验证用）

把上面的能力封装为标准 RESTful 服务，**唯一端点 `POST /chat`**，Bearer Token 认证，支持文本与 Base64 图片、多轮对话，响应 `{"code":0,"msg":"success","data":{"answer","session_id","timestamp"}}`。

```bash
# 启动(在 源码/ 下)；token 取自 config.api_token 或环境变量 KAFU_API_TOKEN
python scripts/chat_server.py --serve --host 0.0.0.0 --port 8000

# 调用
curl -X POST http://127.0.0.1:8000/chat -H "Content-Type: application/json" \
  -H "Authorization: Bearer kafu_sk_20260304" \
  -d '{"question":"如何清洁空气净化器的滤网？"}'
```

**完整接口说明见 [`API_接口说明.md`](API_接口说明.md)**（请求/响应字段、认证、错误码、多模态与多轮示例）。

---

## 目录结构

```
源码/
├─ scripts/
│  ├─ chat_api.py / build_submission.py        # B: 检索+作答运行管线
│  ├─ chat_server.py                           # D: RESTful /chat 接口(文本+多模态+多轮), 见 API_接口说明.md
│  ├─ answer.py / answer_with_image.py         # C: 单题/图片输入(命令行)
│  ├─ build_unified_index.py                   # A-4: 汇总索引
│  └─ apply_*_image_alignment.py / zh_image_alignment_prepare.py  # A-3: 图片对齐
├─ processed/
│  ├─ _build_all.py / _build_generic.py / _build_vr_v2.py / _fix_icebox.py  # A-1: 结构化清洗
│  └─ pilot_cleaning_v2/
│     ├─ <21本中文手册>/   # 每本手册的构建产物: clean_parent_chunks/clean_official_claims/claim_relations.jsonl 等
│     │                    #   (功能键盘手册、冰箱手册、空调手册、相机手册、洗碗机手册 …… 共21本)
│     ├─ _english_split/Manual07 … Manual39/   # 20本英文手册的同类构建产物 + 路由表/产品档案
│     ├─ _unified_index/unified_index.jsonl    # 汇总后的统一检索索引(检索直接读它, 约33MB)
│     └─ _batch_eval/service_answer_cache.json # 客服题答案缓存
├─ Knowlege_module/scripts/build_claim_relations.py          # A-2: 关系组装
├─ config/                                     # 运行配置(API Key 占位符)
├─ 知识库/manual_origin_qc_config.json          # 手册清单/配置(A 部分输入)
├─ question_public.csv                          # 题目
├─ 提交案例/                                     # 官方样例 + 提交结果(对照基准)
└─ README.md
```

---

## 关于结果可复现性（重要说明）

作答依赖大语言模型（`qwen3.7-max`）。**即使温度设为 0，大模型输出仍有运行间微小波动**，故重跑**不会逐字节复刻**已提交 CSV，但产出**相同方法、同等质量**的结果——此为 LLM 类管线固有特性。随包的 `submission_real_last_service_picid_standard_oneline.csv` 即本次提交的实际结果，作为对照基准。
