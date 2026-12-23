# DocPilot · 能回到原文的文档问答

上传手册、扫描件或会议记录，直接提问。展开引用就能对照原句、文件名和页码，也可以把两份文件的规定并排查看。

[观看 62 秒实录](docs/demo/docpilot.mp4) · [跟做演示](docs/demo/README.md) · [使用指南](docs/usage.md) · [安装与恢复](deploy/README.md) · [验收记录](docs/verification.md)

## 这个答案出自哪一页？

> **试用期员工的借阅期限是多久？**
>
> 试用期员工的借阅期限为 28 天。
>
> [《借阅手册》第 2 页](docs/demo/borrowing-guide.pdf#page=2)

这是随仓库提供的两页样例在本地模型上的一次实际回答。系统从检索到的文本块中核对摘录，引用的文件名和页码来自数据库。没有足够依据时，回答会标明依据不足，并返回空引用。

[![桌面端展开引用，可核对文件名、第二页及原文](docs/screenshots/chat.png)](docs/screenshots/chat.png)

## 在本机运行

准备 Git、Python 3.11+、支持 Linux 容器和新版 Compose 的 Docker Desktop。首次构建需要联网。先将 [Qwen3 生成模型](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/blob/main/Qwen3-0.6B-Q8_0.gguf) 和 [Qwen3 Embedding 向量模型](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF/blob/main/Qwen3-Embedding-0.6B-Q8_0.gguf) 两个 GGUF 文件按原名下载到「下载」目录。在 PowerShell 中执行以下命令，每一步成功后再继续。如果使用交付压缩包，先解压并打开含有 `deploy` 的项目根目录，跳过前两行。

```powershell
git clone https://github.com/ki123-gif/docpilot.git
Set-Location docpilot
python -B -X utf8 deploy/stack.py install-models "$HOME\Downloads"
python -B -X utf8 deploy/stack.py preflight
python -B -X utf8 deploy/stack.py up
python -B -X utf8 deploy/stack.py check
```

1. 按[部署手册](deploy/README.md#本地启动)核验本机 CA，在 [localhost 登录页](https://localhost:8448/login) 注册。
2. 创建「员工手册」知识库，上传[两页借阅手册](docs/demo/borrowing-guide.pdf)，等待任务显示「已就绪」。
3. 在「文档问答」中输入上面的问题。点开引用，确认 **28 天** 和 **第 2 页**。再上传[分馆试行规则](docs/demo/borrowing-update.md)，对比两份文件中的期限。

权重默认存入用户主目录的 `DocPilotData/models`。文档和数据库使用独立 Docker 卷。已有站点请先看[升级流程](deploy/README.md#升级与回退)，日常启停用 `start` 和 `stop`。[目录说明](docs/storage.md)列出旧路径兼容规则和备份位置。

## 模型与数据流向

| 操作 | 默认本地模式 | 启用 DeepSeek 后 |
| --- | --- | --- |
| 文档提取、OCR、向量编码、检索、对比分析 | 本机处理 | 仍在本机 |
| 文档问答、联合问答 | 本地 Qwen3-0.6B 生成 | 将问题、相关追问和检索片段交给 DeepSeek |
| 自由聊天 | 本地生成，不检索文档 | 发送本条消息和最多两轮连续聊天记录 |
| AI 摘要 | 本地生成 | 将相关摘录发往云端 |

默认无需 API Key。[切换 Flash 或 Pro](docs/deepseek.md)影响整个站点，会产生 API 费用。资料敏感时请先确认输入框旁的模型标识。小模型在跨段推理和归纳时可能遗漏信息，OCR 对手写或复杂表格也可能误读，请以原件为准。

## 架构与实现

![DocPilot 服务拓扑](docs/architecture.svg)

| 层次 | 技术与职责 |
| --- | --- |
| Web | Next.js、React、TypeScript、Tailwind CSS。同源网关管理会话 Cookie，浏览器解析 POST 流式响应 |
| API | FastAPI、Pydantic、SQLAlchemy、Alembic。Argon2id 密码哈希、JWT 鉴权、资源归属验证 |
| 文档 | 限时子进程提取 PDF、DOCX、TXT 与 Markdown，使用本地 Tesseract 识别图片和扫描 PDF，保留原件和引文位置 |
| 检索 | PostgreSQL 17、pgvector、Qwen3 Embedding。按用户和知识库限定候选范围，结合原文短语、关键词覆盖率和向量相似度排序 |
| 回答 | llama.cpp 与本地 Qwen3，或可选的 DeepSeek。核对候选原文，发送 SSE 增量预览，事务提交后返回最终答复 |
| 运维 | Docker Compose、Caddy、结构化访问日志、PostgreSQL 与文档原件联合备份及恢复演练 |

[设计说明](docs/design.md) · [七张业务表与外键](docs/er.svg) · [API 手册](docs/api.md) · [OpenAPI](docs/openapi.json)

## 项目目录

```text
backend/app/         FastAPI 入口、路由、模型、业务服务和配置
backend/alembic/     数据库迁移
backend/tests/       PostgreSQL 临时表与本地模型测试
frontend/app/        桌面及移动端页面、会话网关、SSE 客户端
deploy/              独立部署、健康检查、API 与浏览器验收、备份恢复
deploy/quality/      合成题集、隔离环境探针、评测指标与交互报告
docs/                技术文档、演示材料和 OpenAPI 快照
docker-compose.yml   仅用于开发的数据库
```

## 质量与适用范围

[持续集成](https://github.com/ki123-gif/docpilot/actions/workflows/ci.yml)检查前端、后端锁文件、Ruff、空库迁移、离线测试和镜像构建。[本地验收](docs/verification.md)另含真实模型、浏览器和恢复演练。[质量报告说明](docs/quality.md)记录了合成题集的检索、引用、拒答与并发压测口径。

适合个人和小规模多账号部署。检索会扫描授权范围内的候选块。后台处理随 API 进程运行，任务进度保存在数据库。公网入口仅提供配置模板，真实域名、证书续期与生产负载仍需单独验证。
