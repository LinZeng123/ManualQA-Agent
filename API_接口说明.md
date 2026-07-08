# 智能体 /chat 接口说明文档

基于清洗后的三层知识库 + 检索 + 大模型的客服/手册问答智能体，对外提供一个 RESTful 接口 `/chat`，支持**文本**与**多模态（文本+Base64图片）**咨询，支持**多轮对话**。

---

## 一、启动服务

在 `源码/` 目录下：

```bash
# 设置认证 token（二选一）
#   方式A: 写在 config/rag_api_config.json 的 "api_token"
#   方式B: 环境变量  set KAFU_API_TOKEN=你的token   (Windows)  /  export KAFU_API_TOKEN=...  (Linux)
# 同时确保 config 里 api_key 为有效 DashScope Key

python scripts/chat_server.py --serve --host 0.0.0.0 --port 8000
```

启动后监听 `POST http://<host>:<port>/chat`。首次启动会加载知识库索引（约 10-15 秒）。

> 测试环境用 HTTP；生产环境请置于 HTTPS 反向代理之后。

---

## 二、基础信息

| 配置项 | 值 |
|---|---|
| 接口类型 | RESTful API（无状态服务，多轮靠 session_id 关联）|
| 核心端点 | `/chat`（唯一交互入口，文本与图片共用）|
| 请求方式 | `POST` |
| 通信协议 | HTTP/1.1（测试）、HTTPS（生产）|
| 字符编码 | UTF-8 |
| 超时建议 | 文本约 20s、含图片约 30s |
| 认证方式 | Bearer Token（必填）|
| 健康检查 | `GET /health` → `{"code":0,"msg":"success","data":{"timestamp":...}}` |

---

## 三、认证

所有 `/chat` 请求必须在请求头携带：

```
Authorization: Bearer {KAFU_API_TOKEN}
```

token 来自服务端 `config.api_token` 或环境变量 `KAFU_API_TOKEN`。缺失或不匹配返回 **401**。
（若服务端未配置任何 token，则为开发开放模式，不校验——生产务必配置。）

---

## 四、请求

### 请求头

| 字段 | 必选 | 说明 |
|---|---|---|
| `Content-Type` | 是 | `application/json` |
| `Authorization` | 是 | `Bearer {token}` |
| `X-Request-Id` | 否 | 请求唯一标识，便于追溯 |

### 请求体（JSON）

| 字段 | 必选 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `question` | 是 | String | - | 用户问题字符串（长度≥1；支持换行、标点）|
| `images` | 否 | String[] | `[]` | Base64 图片列表，0-3 张，每张 ≤5MB |
| `session_id` | 否 | String | 自动生成 | 多轮会话 ID；传入则关联历史，不传则新建会话 |
| `stream` | 否 | Boolean | `false` | 是否流式；当前实现为同步返回完整答案 |

**图片格式**：必须带完整前缀 —— `data:image/{png|jpg|jpeg|webp};base64,{编码内容}`。

> 纯图片（question 为空但有 images）也可处理；question 与 images 至少有一个。

### 请求示例

极简文本：
```json
{ "question": "我想更换健身追踪器的表带，有其他尺寸可选吗？" }
```

多模态（文本 + 图片）+ 多轮：
```json
{
  "question": "图里这个部件怎么装？",
  "images": ["data:image/png;base64,iVBORw0KGgo..."],
  "session_id": "kf_session_889900"
}
```

---

## 五、响应

### 成功（HTTP 200）

```json
{
  "code": 0,
  "msg": "success",
  "data": {
    "answer": "您好，……（智能体返回的答案）",
    "session_id": "kf_session_889900",
    "timestamp": 1741008000
  }
}
```

- `answer`：核心输出，智能体结合知识库给出的答案（产品手册问答会内联 `<PIC>` 配图标记）。
- `session_id`：本轮会话 ID，用于多轮续接（追问时回传它）。
- `timestamp`：响应时间戳（秒）。

### 错误

| HTTP | code | 场景 |
|---|---|---|
| 400 | 400 | `question` 缺失/为空、JSON 非法、图片超 3 张或超 5MB、图片格式不对 |
| 401 | 401 | 缺少或错误的 Bearer token |
| 404 | 404 | 路径不是 `/chat` |
| 500 | 500 | 服务端内部错误 |

---

## 六、处理逻辑（按输入自动路由）

- **纯文本** → 检索知识库（BM25+路由+重排）→ `qwen3.7-max` 结合手册作答。
- **带图片** → `qwen-vl-max` 先识别图片内容/产品 → 以「产品+问题」检索知识库 → `qwen3.7-max` 结合手册作答。最终答案始终由文本模型生成，视觉模型只负责"看图"。
- **多轮** → 同一 `session_id` 会带最近几轮历史，支持"刚才那个再详细点"这类追问。

---

## 七、快速自测（curl）

```bash
curl -X POST http://127/chat \
  -H "Content-Type: application/json" \
  -H "Authorization: Authorization: Bearer your_token_here" \
  -d '{"question":"如何清洁空气净化器的滤网？"}'
```
