# DocPilot API 使用手册

[返回首页](../README.md) · [OpenAPI 3.1 定义](openapi.json) · [逐接口验收脚本](../deploy/e2e/api.py)

当前 FastAPI 应用声明了 **27 条路径、39 个操作**。下表使用后端路径。开发模式可打开 [Swagger UI](http://127.0.0.1:8001/docs)。独立 Docker 部署仅发布 HTTPS 入口，API 在容器内监听 8001。

## 先选调用方式

| 场景 | 入口 | 凭证 |
| --- | --- | --- |
| 本机开发或容器内部的 API 客户端 | `/api/v1/...` | 登录返回 Bearer JWT。后续请求使用 `Authorization: Bearer <token>` |
| 浏览器页面 | 同源 `/gateway/...` | 请求带 `X-DocPilot: web`。网关使用 HttpOnly 会话 Cookie，代为转发令牌 |

浏览器网关登录成功返回 204，Cookie 限定在 `/gateway`，SameSite 为 Strict。HTTPS 部署启用 Secure。`POST /gateway/auth/logout` 清除 Cookie。后端没有刷新令牌或撤销列表，之前签发的令牌在过期前仍须通过签名及用户状态校验。网关会去掉认证错误的正文。Caddy 拦截直接访问的 `/api/*`，容器外不要把 `/docs` 当作公开的 Swagger 入口。

## 从一份 PDF 开始

下表中的 `K`、`D`、`C` 表示以下路径，实际调用时用上一步响应中的 UUID 替换花括号。

```text
K = /api/v1/knowledge-bases/{knowledge_base_id}
D = K/documents/{document_id}
C = K/conversations/{conversation_id}
```

1. 用邮箱注册。登录使用 `application/x-www-form-urlencoded`，把邮箱放进 `username` 字段。默认访问令牌有效期为 30 分钟。
2. 创建知识库，保存返回的 `id`。向 `K/documents` 提交 `multipart/form-data`，唯一文件字段为 `file`。可以使用 [两页示例手册](demo/borrowing-guide.pdf)。
3. 同步上传返回 201 后，可重复调用 `POST K/index` 直到 `remaining` 为 0。网页使用 `?background=true` 接收 202，此时通过 `GET D` 查看进度，`task=completed` 表示解析和向量索引都已完成。
4. 用同一问题调用 `K/search` 和 `K/ask`，先看检索到的候选原文，再看回答实际引用的摘录。需要保留历史时，先创建对话，再向 `C/messages` 或 `C/messages/stream` 提问。

```json
{
  "question": "试用期员工的借阅期限是多久？",
  "top_k": 4
}
```

这次实测回答为“试用期员工的借阅期限为 28 天。”。对应引用的 `page_number` 为 2，`chunk_id` 与第二个文本块相同。`citations[].text` 是通过逐字匹配的摘录，检索接口的 `text` 则是候选块全文。

## 接口索引

除公开探针、注册和登录外，下列业务接口均需登录。未特别标明时使用 JSON 请求体。列表参数 `offset` 从 0 开始，`limit` 范围为 1–100，默认 20，消息列表默认 50。

### 健康、身份和工作台

| 方法与路径 | 成功 | 用途或请求 |
| --- | --- | --- |
| `GET /` | 200 | API 欢迎信息，区别于 Web 首页 |
| `GET /health` | 200 | 进程存活 |
| `GET /health/db` | 200 | SQLAlchemy 执行 `SELECT 1`，返回 `connection=connected` |
| `POST /api/v1/auth/register` | 201 | `email`、8–128 字符的 `password`、可选 `display_name` |
| `POST /api/v1/auth/login` | 200 | 表单 `username`、`password`，返回 `access_token` 和 `token_type` |
| `GET /api/v1/auth/me` | 200 | 读取当前用户 |
| `PATCH /api/v1/auth/me` | 200 | `{"display_name":"林知远"}`，1–100 字符 |
| `GET /api/v1/overview` | 200 | 用户的知识库、文档和对话计数，最近文档和对话各至多 5 条。另含 `bookmarks`、`notes`、`daily_questions`（北京时间从六天前到今天的提问数） |

### 收藏与笔记

| 方法与路径 | 成功 | 用途或请求 |
| --- | --- | --- |
| `GET /api/v1/notebook` | 200 | 按更新时间倒序，默认 50 条，支持 `offset`、`limit` 和单条过滤 `item` |
| `POST /api/v1/notebook` | 201 | 收藏传 `message_id`，重复收藏返回相同的 `id`。笔记传 `knowledge_base_id`、`body` 和可选的 `source` |
| `PATCH /api/v1/notebook/{id}` | 204 | 仅笔记。传入 `body` 和读取时的 `version`，版本过期返回 409 |
| `DELETE /api/v1/notebook/{id}` | 204 | 移除收藏或笔记，原对话和文档不变 |

`source` 必须包含同库的 `document_id`、从 1 起算的 `page` 和 `quote`。非 PDF 使用段号。无法对应原文时返回 422。消息列表的 `bookmark_id` 可用于取消收藏。其他账号访问单条资源会得到空列表或 404。收藏和笔记的来源必须属于条目所在知识库。来源关联异常的条目不会出现在列表和统计中，重复收藏发生来源冲突时返回 409。

### 知识库与文档

| 方法与路径 | 成功 | 用途或请求 |
| --- | --- | --- |
| `POST /api/v1/knowledge-bases` | 201 | `{"name":"员工手册"}`，名称 1–100 字符，描述最多 2000 字符 |
| `GET /api/v1/knowledge-bases` | 200 | 当前用户的知识库 |
| `GET K` | 200 | 知识库详情 |
| `PATCH K` | 200 | 至少提交 `name`、`description` 之一，可用 null 清空描述 |
| `DELETE K` | 204 | 删除该库、文档原件、文本块、对话和消息 |
| `POST K/documents` | 201 | 单份 PDF、DOCX、TXT、MD、Markdown、PNG 或 JPEG（含 JPG）。最大 10 MiB，PDF 最多 300 页，提取后最多 200 万字符 |
| `POST K/documents?background=true` | 202 | 与同步上传使用相同的文件字段。原件和任务入库后立即返回文档对象 |
| `POST D/task?action=cancel` | 200 | 取消处理中或等待中的任务，保留原件和已提交的进度 |
| `POST D/task?action=retry` | 200 | 重新排队处理失败或取消的文档，返回更新后的对象 |
| `GET K/documents` | 200 | 文档列表和处理状态。可重复传 `ids` 筛选当前库的文档，每次最多 50 个 UUID。先筛选再分页，批量查询时请设置相应的 `limit` |
| `GET D` | 200 | 文档元数据、页数或段数、文本块数和错误信息 |
| `GET D/chunks` | 200 | 文本块、原始页码或段号和块序号。可用 `page_number`（从 1 起）先按页或段筛选，再用 `offset` 和 `limit` 分页 |
| `GET D/pdf` | 200 | 仅限本人已就绪的 PDF，其余格式返回 404。返回 `application/pdf`，禁止缓存 |
| `GET D/image` | 200 | 本人已就绪的 PNG 或 JPEG 原图，返回 `image/png` 或 `image/jpeg`，禁止缓存。未就绪返回 409，其他格式或非本人资源返回 404 |
| `GET D/overview` | 200 | 本地摘要、分布在全文的要点、识别出的章节标题、最多 5 个推荐问题，主题会在摘录中核对，无模型请求 |
| `POST D/synthesis?generation=local` | 200 | 按当前模型提炼摘录并生成问题。将 `generation` 替换为当前模型标识，不一致返回 409 |
| `DELETE D` | 204 | 删除原件及文本块，历史消息中的引用快照保留 |

Docker 部署提供本地简体中文和英文 OCR。PNG、JPG、JPEG 须为单帧，最多 2400 万像素且长边不超过 16000 像素。每份 PDF 最多 20 个无文字且含图像的页面可送识别，超过上限将导致整份解析失败。普通空白页不占识别名额。

文档响应的 `ocr_pages` 只记录成功识别出文字的物理页号。例如第一页有原生文字、第二页空白、第三页是扫描件时返回 `[3]`，通过 `GET D/chunks?page_number=3` 查阅识别文字。图片返回 `[1]`，其引用仍按提取后的段号定位。旧文档及未使用 OCR 的文件返回 `[]`。

PDF 的 `page_number` 从 1 开始，保留原页码。其余格式以最多 800 字符为一段，在后段优先按换行和句末拆分，`page_number` 从 1 开始表示正文段号，`page_count` 表示段数。用 `GET D/chunks?offset=N&limit=1` 获取第 N+1 段。DOCX 提取主文档正文和表格，主 XML 最大 16 MiB，不加载外部资源。

文档的 `task` 在旧数据和同步上传时可为空。后台任务流转为 `queued` → `parsing` → `indexing` → `completed`。临时失败进入 `retry_wait`，`retry_count` 表示本批次已安排的重试次数。`indexed_chunks` 是已提交的向量数。解析阶段尚无总片段数。终态 `failed` 与 `cancelled` 在旧版 `status` 字段中都表现为 `failed`，请用 `task` 区分。后台文档仅在完成后进入检索。

重复上传返回 409，`detail.code` 为 `duplicate`，`detail.document_id` 和 `detail.filename` 指向本库已有文档。任务状态不允许操作时返回 409，先刷新。操作其他账号文档返回 404。

### 检索与问答

问题为 1–600 字符，`top_k` 默认 4，范围 1–6。检索会先尝试补齐待处理向量。

| 方法与路径 | 成功 | 用途或请求 |
| --- | --- | --- |
| `POST K/index` | 200 | 无请求体。返回本次写入数 `indexed` 和待处理数 `remaining` |
| `POST K/search` | 200 | 优先返回命中具体原文短语的候选块，其余结合关键词覆盖率和余弦相似度排序 |
| `POST K/ask` | 200 | 单次回答，返回 `answer`、`answered`、`citations`，不写对话历史 |

返回的 `similarity` 保留原始余弦相似度。短语命中和高关键词覆盖率都可能使低于向量阈值的片段入选，详见[检索规则](design.md)。普通文档问答和 `K/ask` 对「文中如何描述“……”？」等明确查找原话的问题，可直接返回同一文本块内的连续摘录。同步和流式接口均保留引用。

### 对话与流式响应

| 方法与路径 | 成功 | 用途或请求 |
| --- | --- | --- |
| `POST K/conversations` | 201 | 传 `{}` 或 `{"title":"图书借阅"}` |
| `GET K/conversations` | 200 | 可用 `?q=借阅` 匹配当前知识库内的标题、提问和回答。置顶优先，组内按最近更新排序 |
| `GET C` | 200 | 标题、置顶状态、消息数量和时间 |
| `PATCH C` | 200 | 传 `{"title":"借阅记录","pinned":true}`，至少提供一项。标题去除首尾空白后为 1–100 字符 |
| `DELETE C` | 204 | 删除对话及消息、引用快照 |
| `GET C/messages` | 200 | 默认从最早消息开始。`latest=true` 时从最新消息计算 `offset` 和 `limit`，返回的页内消息仍按 `position` 从早到晚排列 |
| `PATCH C/messages/{message_id}/feedback` | 200 | 传 `{"feedback":"helpful"}`、`{"feedback":"unhelpful"}` 或 `{"feedback":null}`。只能评价回答，返回更新后的消息 |
| `POST C/messages` | 201 | 同步保存问答，返回 `question` 和 `answer` 两个消息对象 |
| `POST C/messages/stream` | 200 | POST 问题 JSON，读取 `text/event-stream`，完成后保存问答 |

搜索词最长 100 字符，按子串匹配，`%` 和 `_` 均视作普通字符。搜索结果仍可用 `limit` 和 `offset` 分页。

两个发送消息的接口都接受可选字段 `mode`。省略时使用 `"auto"`，完整的问候、致谢、身份和能力询问由应用直接回答，其他问题走文档检索。证据不足时继续拒答。`K/ask` 始终只做文档问答。

显式发送 `{"question":"帮我写一份读书计划","mode":"chat"}` 启用自由聊天。本轮不执行检索，可携带同一对话最近连续的两轮自由聊天，每条历史回答最多取前 1000 字符。遇到文档问答或本地直答时停止回溯。两种模式均校验资源归属和 `X-DocPilot-Model`（如提供），均按问答对保存。直答和自由聊天成功时 `answered=true` 且 `citations=[]`，不得将其展示为有文档支持的答案。

在文档模式下传入可选的 `document_id` 将检索限定到当前文档。省略时仍在当前库检索。对于“这份文档主要讲了什么？”之类的整篇总结请求，后端本地扫描该文档全部可读文本块，返回带原文引用的 Markdown 列表，`similarity` 为空。多份文档且未指定目标时会提示先选择。自由聊天忽略该字段。

对话的同步与 SSE 两种发送接口支持多文档 `scope`。例如，用实际的文档 UUID 替换示例中的两个值。

```json
{
  "question": "试用期员工的借阅期限分别是多少天？",
  "scope": {
    "task": "compare",
    "ids": ["12345678-1234-4234-8234-123456789001", "12345678-1234-4234-8234-123456789002"]
  }
}
```

- `scope.ids` 要求 2–4 个不同的 UUID，均属于当前用户、当前库且已就绪。不可与 `document_id` 或自由聊天组合。参数冲突返回 422，任一文档不可用返回 404，不会扩大检索范围。
- `task=compare` 在本机生成原文对照表。问题为「对比所选文档的主要异同」时抽取各文档的全文要点，其他具体问题按相关度挑选原句。同单位数值与原句比较仅覆盖选出的摘录。
- `task=ask` 联合检索并用当前模型回答。分文档排名后再合并，候选上限是 `top_k` 与选中文档数的较大值，仍执行相似度过滤。模型结果未能覆盖全部文档时，仅列出可核验引文、与问题关键词匹配的原文，或提示依据不足。多文档消息在完成校验后返回正文。
- 用户问题会保存 `scope`。重发时应同时传回该字段。回答的 `citations` 仍包含真实文件名、页码或段号、文本块 ID 及原文。

两个发送接口都支持 `replay_from`，值为同一对话中原始**用户问题**的消息 ID。仍需传入 `question`，可改写。服务端只从原问题之前的记录中选取上下文，重复重发沿用原先的截止位置。成功后在末尾添加一对新消息，历史消息、引用和反馈保持原样。

客户端应显式发送所需的 `mode` 和适用的 `document_id`。新版用户消息会返回这两个字段，`mode` 为空表示旧记录未保存原始范围。网页重发旧问题时显示当前选择并等待确认。已记录的单篇文档或选中范围内的任一文档不可用时，网页禁用重发。

流式请求需要发送 JSON，浏览器使用 `fetch` 和可读流。按空行分隔 SSE 帧，处理跨网络分块的半帧，并忽略以冒号开头的注释行。[前端解析代码](../frontend/app/lib/api.ts)展示了完整处理方式。

| 事件 | 数据 | 客户端动作 |
| --- | --- | --- |
| `start` | `conversation_id` | 请求已通过检查，开始本轮预览 |
| `delta` | `text` | 追加预览，可能收到多次 |
| `done` | `question`、`answer` | 事务已提交，用最终消息替换预览，以 `answer.citations` 展示来源 |
| `error` | `status`、`detail` | 丢弃预览。连接中断或缺少结束事件时先重新读取历史 |

### 失败时如何处理

后端 `/api/v1/` 的常规响应与已处理的错误响应均带 `Cache-Control: private, no-store` 和 `X-Content-Type-Options: nosniff`。直接调用后端时可用 `X-Request-ID` 对照访问日志。

参数校验返回 422 时，`detail` 数组中的每项只包含位置 `loc`、错误类型 `type` 和简短提示 `msg`。未声明的额外字段不回显字段名。文档解析失败、重复上传等业务错误仍保留原有结构。数据库操作失败且业务层没有单独处理时返回 503，日志保留异常类别与请求编号。

- **401 / 403**　检查登录状态。浏览器另需检查请求是否同源，以及是否携带网关头。
- **404**　资源不存在或不属于当前用户。跨账号请求不透露其他用户的资源细节。
- **409**　邮箱重复、向量尚未全部写入，或推理期间对话及来源被修改。仅在 `detail.remaining` 为正数时继续补索引。此时尚未写入问答，网页会重试原请求，沿用单篇或多篇文档范围。手动调用 `K/index` 仍会处理全库。对话冲突先刷新历史。
- **413 / 415 / 422**　检查文件大小、格式和输入。文档提取失败可能已留下 `failed` 记录，读取 `detail.document_id` 后再决定是否清理。
- **502 / 503 / 504**　检查模型响应、数据库、存储和超时。不要盲目重发写请求。
- **200 且 `answered=false`**　没有足够依据或摘录核验未通过。引用列表为空，用户可以换问法或补充文档。
