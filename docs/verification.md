# 本地交付验收记录

最近一次文档问答质量对照见[合成题集与评测报告](quality.md)。以下记录按验收时的版本保留。

**2026-12-18 · Windows / Docker Desktop / Chrome**

验收范围为本机独立部署和一次性测试环境。完整命令及依赖见[运维说明](../deploy/README.md)。测试环境与录制环境使用不同的临时数据库。演示视频保留一轮问答，自动化测试另外验证了追问。

| 项目 | 实际结果 | 复验入口 |
| --- | --- | --- |
| HTTPS 和数据库 | 校验本地 CA 与主机名，首页、登录页、两个探针均为 200，数据库返回 connected，容器内 /docs 为 200 | `deploy/stack.py check` |
| Python 测试 | 68 项通过，含 15 项 DeepSeek 离线测试，启用本机模型测试，使用 PostgreSQL 临时表 | [backend/tests](../backend/tests) |
| OpenAPI | 运行时定义与随附 JSON 一致，19 条路径的 28 个操作全部调用成功 | [deploy/check_api.py](../deploy/check_api.py) |
| 双账号隔离 | 第二个账号无法读取第一个账号的库、文档、对话或消息，检索和删除文档也返回 404 | [API 验收用例](../deploy/e2e/api.py) |
| 文档和回答 | 录制用 PDF 共 2 页，生成 2 个文本块及 2 条向量。回答包含 28，引用关联第 2 页文本块 | [原件](demo/borrowing-guide.pdf) · [原文预览](screenshots/chunks.png) · [引用](screenshots/chat.png) |
| 删除语义 | 删除文档后空库问答返回 `answered=false`，旧消息引用仍可读取 | `deploy/check_api.py` |
| 浏览器端到端 | 注册、重复注册、错密登录、登录成功、建库、上传、索引、两轮问答、刷新历史、设置与移动端删除通过 | [Playwright 脚本](../deploy/e2e/docpilot.cjs) |
| 流式预览 | 浏览器首轮观察到 12 次不同的预览文本，最终消息写库。这个次数是单次观测值 | `deploy/stack.py e2e` |
| 恢复演练 | 在另一套临时卷恢复 1 用户、1 知识库、1 PDF、2 文本块、2 向量、1 对话及 4 条消息。迁移版本和 PDF 摘要一致 | [恢复脚本](../deploy/stack.py) |
| 前端工程 | TypeScript、ESLint 和 Docker 生产构建在本地部署阶段通过 | [前端配置](../frontend/package.json) |

## DeepSeek 接入验证

[接入说明](deepseek.md) · [离线协议用例](../backend/tests/test_deepseek.py)

- 使用 HTTP 测试传输层验证普通请求、SSE、错误处理、账号预检和样例调用。测试无真实凭证，不作为线上回答质量证明。
- Docker 容器与官方域名的 TLS 握手成功。临时部署用随机占位值验证 API 密钥挂载，Chrome 在 1370 和 390 像素宽度检查了云端处理提示。切回本地后账号和知识库保留。
- 上述协议测试、实录和浏览器端到端回归使用离线响应或本地模型。下面是单独进行的真实 API 验收。

### 2026-12-18 · DeepSeek Flash 真实问答

在运行中的 Docker API 容器内，通过 FastAPI TestClient 上传 [借阅手册](demo/borrowing-guide.pdf)，调用项目的本地向量模型、PostgreSQL 检索和真实 DeepSeek Flash。采用连接级临时表和临时 PDF 目录，测试结束后不保留测试账号和会话。两页文件产生两个文本块，两条向量均已写入。五次检索都命中两页并实际请求了模型。

| 测试 | 实际结果 | 引用核验 | 接口耗时 |
| --- | --- | --- | --- |
| 试用期员工的借阅期限是多久？ | 试用期员工的借阅期限为 28 天。 | 第 2 页，1 处 | 0.78 秒 |
| 同一对话追问“具体是几天？” | 试用期员工的借阅期限是 28 天。 | 第 2 页，1 处 | 0.68 秒 |
| 首次借书的凭证及图书已借出时如何处理 | 携带本人员工卡，可在服务台登记预约 | 第 1 页，2 处 | 0.55 秒 |
| 按顺序说明证件、期限、续借条件和闭馆后还书方式 | 员工卡、28 天、向服务台确认有无其他读者预约、使用入口旁的还书箱 | 第 1 页 1 处，第 2 页 3 处 | 0.72 秒 |
| 试用期员工一次最多可以借几本书？ | 手册未说明，模型返回空摘录和空回答，应用提示“当前知识库中没有找到足够的原文依据。” | 无引用，answered=false | 0.48 秒 |

前两问走 SSE，各收到 10 个 delta 和结束事件，临时历史中共 4 条消息。后三问走单次问答。共 8 处引用已逐字比对对应页文本。耗时为本次从发起问题到完整响应返回，含检索，不含上传、建索引和浏览器渲染。小样本结果不代表通用准确率或性能。未测试 Pro。

## 2026-12-18 · 对话模式更新复验

上面的 68 项测试和实录对应早期版本。本次更新后，启用本机模型运行 pytest，74 项通过。TypeScript、ESLint、生产镜像构建、OpenAPI 快照比对及 28 个 API 操作均通过。

- 隔离环境使用 Chrome、本地 Qwen、合成 PDF。验证模型身份直答、自由聊天、切回文档问答、两轮引用和历史恢复、移动端布局及备份恢复。没有向 DeepSeek 发送用户文档。
- 本机主站使用独立连接的临时表验证“你是什么模型”和“你好”的 SSE 与历史。模型身份由当前配置直接返回。自由聊天的 DeepSeek 请求格式、增量内容和结束事件通过离线测试，本轮未做真实付费云端聊天。
- 在当前 Windows 用户下，新 Edge 会话使用默认 TLS 校验访问本机登录页返回 200。使用模拟账号数据检查 1440、390 和 360 像素宽度下的模式切换、模型名和云端处理提示。

## 2026-12-19 · 阅读器与全文总结

前文保留早期验收数据。当前版本在 Windows 和 Docker Desktop 上通过以下检查。

- 后端 81 项 pytest 通过，包含 300 页分段取样、章节识别、原文与权限、总结保存、单文档检索、云端响应模拟。TypeScript、ESLint、Docker 生产镜像构建通过。
- 隔离环境的 OpenAPI 快照匹配，22 条路径的 31 个操作通过，涵盖原件读取、本机全文提取、Qwen 摘要和跨账号拒绝。
- Chrome 使用合成 PDF，验证上传后的自动要点、生成摘要、推荐问题填入、移动端切换、引用定位及第 2 页“28 天”文字高亮。两轮消息刷新后保留。对纯内存的 Markdown 样例检查表格、代码、数学公式及屏蔽内嵌 HTML 与外部图片。临时卷备份恢复通过。
- 主站通过 TLS、健康检查和接口快照核对。独立 Edge 会话按默认信任设置访问登录与聊天页面，在模拟账号和公开 PDF 上验证 DeepSeek 费用确认、取消后零写入、章节跳转和文字高亮。未使用真实付费 API 测试摘要。

全文总结默认提取原文片段。章节识别依赖文本格式，文字层不一致时只能定位到页。长文档测试检查覆盖范围，不代表总结准确率或性能。

## 2026-12-19 · 对话管理与重发

- PostgreSQL 临时库升级、回退到 `def9d2efeb2c`、再升级到 `48c4d6a910a2` 均成功。85 项 pytest 通过，覆盖账号隔离、标题和消息搜索、反馈撤销、重复重发和追问上下文截止位置。TypeScript、ESLint、Docker 生产镜像构建通过。
- 隔离容器内，OpenAPI 快照相符，23 条路径的 33 个操作通过。Chrome 和本地模型完成桌面及 390 像素宽度回归，验证搜索定位、置顶、重命名、反馈刷新保留、重发确认、保留草稿和旧记录、移动端管理及备份恢复。复制测试拦截页面剪贴板调用，核对传入的内容，未覆盖系统剪贴板。
- 主站升级前的备份在隔离项目中恢复并执行新迁移。主站升级后比对原有对话和消息的逐行摘要、表行数、向量数与文档清单，结果一致。运行中 API 的 OpenAPI 与仓库快照相符。
- Windows 和 Edge 默认 TLS 校验通过。Edge 在主站页面使用模拟账号、历史消息及示例 PDF 核验费用提示、旧消息回退提示、单文档范围及文档缺失时禁用重发。无写请求，本轮没有调用付费模型。

## 2026-12-19 · 多格式与多文档问答

- 临时 PostgreSQL 完成 `48c4d6a910a2` 和 `b3e29f721ba4` 间的升级、回退和再次升级。94 项后端测试通过，覆盖文本编码、DOCX 正文与表格、异常文件、跨账号拒绝、多文档范围、重发与缺失文件。TypeScript、ESLint 和生产构建通过。隔离项目的 23 条路径、33 个 API 操作通过。
- Chrome 桌面和 390 像素宽度回归用合成的借阅手册、Word 修订版、TXT 附录和 Markdown 新规，分别为 28、35、35、42 天。对比表列出四份原文，点击 Word 引用定位并高亮 35 天，刷新后重发范围保留。
- 联合问答只选择 PDF 和 Word。首次验证时本地模型没给出有效引文。加入原文回退后复验，能展示两份逐句摘录和 28、35 天，未引入 42 天。对无关问题仍拒答。该结果验证了可定位的原文回退，不能据此推断模型能正确概括所有文档。
- 混合备份在空卷中恢复了四种原件、5 个文本块和向量、2 条对话、8 条消息。主站迁移前另行备份并完成隔离恢复演练，升级后逐行核对原对话及消息，数量和内容一致。
- 主站 Windows 默认信任及 Edge TLS 校验通过。使用模拟文档检查选中文件、费用提示和本地处理说明，无主站数据写入。本轮未向 DeepSeek 发送文档或调用付费模型。

## 2026-12-19 · 前端交互

- TypeScript、ESLint 和前端生产构建通过。隔离 Chrome 验收覆盖登录示例、减少动画、侧栏折叠记忆、快速打开、提问灵感和还原草稿。连续在同一问答页打开 DOCX 和 Markdown，核对阅读器选中的实际文件。
- 使用临时文件模拟首条请求暂停并返回 415，点击停止后确认只有一次上传请求，后续文件已跳过。另一次同时选择 3 个有效文件和 1 个不支持的文件，逐项显示结果，筛选和排序均通过。登录、文档和问答流程复测覆盖 1370、768 和 390 像素宽度。
- 通过 8448 主站的默认 TLS 校验。独立 Edge 会话使用模拟数据测试输入撤销、回到最新消息、同页快速切换和 360 像素宽度的导航与筛选。未提交主站写请求。

## 持续集成与本机复验

[DocPilot CI](../.github/workflows/ci.yml) 在推送到 `main`、打开或更新拉取请求时运行，也可以在 [Actions](https://github.com/ki123-gif/docpilot/actions/workflows/ci.yml) 手动触发。三个任务并行执行，权限为只读，不发布镜像，不连接本机主站。

| 任务 | 检查内容 |
| --- | --- |
| frontend | Node 24 安装锁定依赖，运行[聊天单元测试](../frontend/tests/chat-state.test.mts)，生成 Next.js 路由类型，执行 TypeScript 和 ESLint |
| backend | Python 3.14 校验安装包哈希和依赖一致性，复核两份锁文件，执行 Ruff 和评测脚本测试，再用临时 PostgreSQL 17 + pgvector 验证迁移及离线 pytest（含 OpenAPI 快照比对） |
| images | 检查 Git 跟踪路径和两个配置模板，验证 Compose 配置，构建 API、OCR 和 Web 生产镜像 |

在仓库根目录使用 PowerShell。需要已安装开发依赖的 Python 环境、Docker Linux 容器和 Node 24。后端脚本将源文件复制到临时目录，随机生成测试密码，只绑定回环地址的临时端口，完成后停止并移除测试容器。无需准备开发数据库、模型权重或 DeepSeek 密钥。

```powershell
$python = ".\backend\.venv\Scripts\python.exe"
& $python -B deploy/check_repo.py
& $python -m pip install --require-hashes --only-binary=:all: -r backend/requirements-dev.txt
& $python -m pip check
& $python -B deploy/lock_backend.py --check
& $python -m ruff check backend deploy
& $python -B -m unittest discover -s deploy/quality
& $python -B deploy/test_backend.py
Push-Location frontend
npm ci --no-audit --no-fund
npm test
npm run typecheck
npm run lint -- app scripts tests --max-warnings=0
Pop-Location
docker compose -p docpilot-ci --env-file deploy/stack.env.example -f deploy/compose.yaml config --quiet
docker build -t docpilot-api:ci backend
docker build -t docpilot-ocr:ci deploy/ocr
docker build -t docpilot-web:ci frontend
```

提交前先暂存准备发布的文件，再运行 `check_repo.py`。脚本检查 Git 索引中的文件名和模板赋值，只报告文件路径和行号。它不会扫描历史提交、图片或任意源码中的密钥。真实模型测试、浏览器回归和恢复演练仍需单独执行。

## 2026-12-19 · 主导航伸缩

隔离 Chrome 测试验证了 234px 拖到 300px、收起后刷新保持 76px、展开恢复 300px、方向键调宽和双击复位。390px 宽度保留手机抽屉。主站单独替换 Web 后，四个 HTTPS 检查均为 200，前端资源包含调宽逻辑和样式。

## 2026-12-19 · 工作台与收藏笔记

- 使用 `deploy/test_backend.py` 从空库升级到 `d1905b34a781`，87 个测试通过，9 个需要模型的测试跳过。新增用例覆盖跨账号拒绝、收藏去重、删除对话、摘录校验、编辑版本冲突及文档删除后的摘录保留。
- `deploy/check_api.py` 使用隔离账号及样例 PDF 验证 25 条路径、37 个操作，运行时接口与 OpenAPI 快照一致。
- Chrome 测试覆盖手机 PDF 选文填入草稿、不自动发送、DOCX 选文笔记、收藏开关、笔记增删改查、刷新和来源回跳。桌面、平板、手机工作台均检查页面宽度。
- 隔离恢复复验包含 4 份文档、8 条消息、1 条收藏和 1 条笔记。旧版备份另在临时卷验证恢复和升级，保留原有数据库。

## 2026-12-20 · 后台文档任务

- `deploy/test_backend.py` 从空库完成迁移，92 项通过，9 项本地模型测试跳过。覆盖旧文件比对、跨账号隔离、过期租约、取消后的迟到结果、故障重试上限和从已提交的向量批次恢复。
- `deploy/check_api.py` 用临时账号和示例文件验证 26 条路径、38 个操作，含异步受理、失败任务重试和重复内容返回 409。
- `deploy/check_tasks.py` 在一次性项目中让向量服务离线，并发提交相同文件，一次返回 202，另一次返回 409。另一份不同的文件也进入任务队列。取消其中一项，退出客户端并重启 API。取消状态保留，恢复该任务后两项均完成索引，片段数量一致。
- 隔离 Chrome 在 79 个片段的 TXT 任务上实际操作取消、刷新、恢复和处理中删除。另测空白文档失败后重试、四种格式自动索引、文档筛选与移动端显示。备份恢复验证保留文档、向量、对话、收藏与笔记。升级前的备份另在临时卷从 `d1905b34a781` 完成迁移到 `f42c08b571ae`。

## 2026-12-21 · 图片和扫描 PDF

- `deploy/test_backend.py` 从空库迁移至 `a5d794ca0911`。116 项通过，9 项本地模型测试跳过。覆盖图片签名、原图权限、物理页码、空白页、按页查询和 OCR 页数限制。
- `deploy/check_api.py` 使用合成中英文印刷体，调用真实 Tesseract 和本地模型。验证 27 条路径的 39 个操作，包括 PNG、JPEG、扫描 PDF 和混合 PDF。第一页保留原生文字，第二页空白，提问命中第三页扫描文字并返回第 3 页引用。
- Chrome 验证图片筛选、原图放大与缩小、扫描页文字展开、划词填入草稿，以及 390 和 1370 像素宽度下的布局。独立恢复验证 6 份原件的校验值及 8 个文本块和向量、2 条对话、8 条消息、2 条收藏或笔记。
- 另用升级前的备份在空卷演练从 `f42c08b571ae` 升级。上述合成样本只验证功能，无法据此推算真实扫描件识别准确率。

## 长对话与文档处理性能

`deploy/stack.py e2e` 先在独立浏览器上下文执行 [performance.cjs](../deploy/e2e/performance.cjs)。用内存响应模拟 240 份文档（其中 1 份正在建立索引）和 160 条历史消息。浏览器宽度为 1370 像素。该部分不写入账号或业务数据，后续浏览器流程使用临时部署的真实 API。

| 检查项 | 优化前 4de8a6d | 优化后 |
| --- | ---: | ---: |
| 普通对话首次取回消息数 | 160 | 40 |
| 模拟输入到下一动画帧的中位耗时 | 44 ms | 8 ms |
| 文档列表初次加载后，5 秒内的进度请求数 | 9 | 3 |
| 上述请求累计取回的文档记录数 | 720 | 3 |
| 在同一知识库依次打开 A、B、A 的摘要请求数 | 3 | 2 |

上翻时，旧消息按首条消息位置向前补载，测试核对 160 条消息和滚动锚点。搜索和收藏回跳仍读取完整历史。摘要在当前知识库页面内最多复用 4 份，离开后不写入持久存储。任务进度按最多 50 个 ID 一批刷新，标签页隐藏时暂停。切回文档管理、上传或删除后仍会核对完整列表。

在同一台机器的本地站点模拟逐字输入，跳过最初两个输入，统计其余 12 次输入事件到下一次动画帧的耗时。该数值受硬件、刷新率和调度影响，不作为通过门槛。这里测量的是界面响应和数据请求量，未测量 DeepSeek 生成速度。

这轮离线后端测试 117 项通过，9 项本地模型用例跳过。独立环境另用本机模型验证全部 39 个 API 操作、Chrome 桌面与移动端流程以及备份恢复。PDF 验收从桌面切换到手机宽度，确认画布更新时文字层仍连接在原页面上，再验证高亮选文填入提问草稿。

## 复验顺序

在仓库根目录使用 PowerShell。前两条独立验收命令需要已构建的镜像。浏览器回归另需 Chrome、Node.js、Playwright Core、Pillow 和 ReportLab，依赖安装见[运维说明](../deploy/README.md)。

```powershell
$python = ".\backend\.venv\Scripts\python.exe"
& $python -B -X utf8 deploy/check_api.py
& $python -B -X utf8 deploy/stack.py e2e
```

原有开发数据库完成迁移后，可以独立运行 pytest。测试和 `run_dev.py --example` 使用 `.env.example` 和临时 JWT 密钥。请在当前终端提供本地开发数据库的 `POSTGRES_PASSWORD`，不要把密码写回示例文件。地址、端口、库名和用户名如与示例不同，也请设置对应的环境变量。仅在两个本地模型端点就绪时启用 `DOCPILOT_TEST_MODELS`。

```powershell
$env:POSTGRES_PASSWORD = [System.Net.NetworkCredential]::new("", (Read-Host "Local PostgreSQL password" -AsSecureString)).Password
# $env:DOCPILOT_TEST_MODELS = "1"
& $python -B -X utf8 -m pytest -q --tb=short -p no:cacheprovider backend/tests
```

## 如何解读

- 浏览器测试中的未登录 401、重复注册 409、错误密码 401 均有对应断言。认证流程和接口成功状态分开检查。
- 早期本机与 Docker 使用不同的 FastAPI 版本，上传字段的 `format: binary` 标注曾有差异。锁定依赖后，两边生成的 27 条路径与仓库快照一致。[离线测试](../backend/tests/test_openapi.py) 会比较整份接口定义。若有差异，先复核依赖版本和接口行为，确认是预期变更后再更新快照。
- 此次测试不提供准确率、吞吐量、并发上限或上线可用率结论。恢复测试使用新卷，没有覆盖原有数据库。
