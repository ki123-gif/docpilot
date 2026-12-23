# 本地部署与运维

[首页](../README.md) · [目录与数据保管](../docs/storage.md) · [模型切换](../docs/deepseek.md) · [项目验收](../docs/verification.md)

以下 PowerShell 命令从仓库根目录执行。先确保 Docker Desktop 使用 **Linux 容器**，Compose 支持 `!override` 和 `start --wait`，主机有 Python 3.11+。管理本地站点只需 Python 标准库。首次构建会下载基础镜像、OCR 语言包和锁定的依赖，API 镜像使用 Python 3.14，Web 镜像使用 Node 24。每一步成功后再执行下一步。

| 目标 | 操作 |
| --- | --- |
| 首次部署 | [准备模型](#从干净的工作副本启动) → [启动和核验证书](#本地启动) |
| 打开已有站点 | `python deploy/stack.py start`，已在运行时用 `check` |
| 关闭并保留数据 | `python deploy/stack.py stop` |
| 查看目录、验证环境 | `python deploy/stack.py paths` 或 `python deploy/stack.py preflight` |
| 更新版本 | [先备份、演练，再升级](#升级与回退) |
| 丢失数据或需要回退 | [从备份恢复独立站点](#恢复到独立站点) |

## 从干净的工作副本启动

仓库不带模型。将 [Qwen3-0.6B Q8_0](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/blob/main/Qwen3-0.6B-Q8_0.gguf) 与 [Qwen3-Embedding-0.6B Q8_0](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF/blob/main/Qwen3-Embedding-0.6B-Q8_0.gguf) 下载到同一个目录，保留表中的原始文件名。已有本地模型可将下面的下载目录替换为模型所在文件夹。需要更换磁盘或沿用旧站点时先查看[目录兼容规则](../docs/storage.md)。

| 文件名 | 本次验收的 SHA-256 |
| --- | --- |
| Qwen3-0.6B-Q8_0.gguf | `9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031` |
| Qwen3-Embedding-0.6B-Q8_0.gguf | `06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439` |

```powershell
python --version
docker compose version
docker compose start --help
python -B -X utf8 deploy/stack.py install-models "$HOME\Downloads"
python -B -X utf8 deploy/stack.py preflight
```

`install-models` 先验证两份文件的 SHA-256，复制到用户主目录的 `DocPilotData/models` 后再校验，保留原件。`preflight` 显示实际路径，检查 Docker、Compose 配置和权重摘要，并用无网络的临时容器只读检查文件大小及 GGUF 文件头。首次预检可能拉取 `python:3.14-slim`。若提示挂载失败，检查 Docker 文件共享和磁盘权限，避免把模型放在临时目录。

## 本地启动

```powershell
python -B -X utf8 deploy/stack.py up
python -B -X utf8 deploy/stack.py check
```

`up` 构建 API、OCR、Web 镜像，启动服务，执行 Alembic 迁移并验收 HTTPS。默认只发布 `127.0.0.1:8448`，使用 [localhost 登录页](https://localhost:8448/login)。`docpilot-stack` 使用专属数据卷。根目录的 [docker-compose.yml](../docker-compose.yml) 仅用于开发数据库。两者账号和文件分开，首次使用独立部署请注册。

Caddy 本地 CA 不会自动加入 Windows 信任库。浏览器可能提示证书不受信任。可先使用 `check` 命令验证，脚本只在本次连接中使用此部署的公开 CA 证书，并验证域名。不要忽略浏览器的证书警告或导出 CA 私钥。下面只复制公开的 CA 证书到用户目录。核验后按本机要求信任它。恢复站有另一套 CA。

```powershell
$dc = @("compose", "-p", "docpilot-stack", "--env-file", "deploy/stack.env.example", "-f", "deploy/compose.yaml")
docker @dc cp edge:/data/caddy/pki/authorities/local/root.crt "$HOME\docpilot-stack-ca.crt"
Get-FileHash "$HOME\docpilot-stack-ca.crt" -Algorithm SHA256
docker @dc ps -a
docker @dc logs --tail 30 api
```

`keys` 和 `migrate` 完成后应以状态码 0 退出，另七个服务保持运行。`check` 从运行中的容器读取实际映射端口，校验 TLS、首页、登录页、两个健康探针和内部接口文档。再上传[示例手册](../docs/demo/borrowing-guide.pdf)，核对「试用期员工的借阅期限是多久？」的第 2 页引用。

日常 `stop` 保留容器和数据卷，`start` 复用已创建的服务，不构建或迁移。若容器已被移除，先核对卷和版本再用 `up`。默认使用本机 Qwen，需要云端生成时按 [DeepSeek 切换说明](../docs/deepseek.md)操作。

## 配置和日志

- [compose.yaml](compose.yaml) 定义本地服务。[compose.deepseek.yaml](compose.deepseek.yaml) 只供模型启动器使用。[compose.public.yaml](compose.public.yaml) 用于[公网模板校验](#云端配置预检)。
- [stack.env.example](stack.env.example) 保存非敏感默认值。通过终端环境覆盖 `HTTPS_PORT`、`TOKEN_MINUTES`、`PYTHON_INDEX`、`DOCPILOT_HOME` 和 `MODEL_DIR`，更改配置后需重建相关容器。使用相同设置运行后续命令。
- 初始化任务给新部署单独生成数据库管理密码、应用密码和 JWT 签名密钥。口令文件保存在各自的 Docker 卷。API 使用权限受限的 `docpilot_app`。正常重启复用已有凭证。
- 外部入口提供页面、同源 `/gateway`、`/health` 和 `/health/db`。直接的 `/api/*` 被拦截。FastAPI 的 `/docs` 在容器内检查。Caddy 将流式回答转发到浏览器。
- 每个容器使用 Docker local 日志驱动，单文件 10 MB，最多 3 个文件。API 的 JSON 访问日志包含请求编号、UTC 时间、方法、路由模板、HTTP 状态、完成标记和耗时。数据库异常的访问事件另含异常类别，SQLAlchemy 隐藏绑定参数。排查时可提供请求编号，不要分享完整日志、数据库备份或密钥。参考 [OWASP 日志指南](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html)。

## 数据备份和恢复演练

```powershell
python -B -X utf8 deploy/stack.py backup
# 将终端中 Backup verified 后的完整目录粘贴到提示符，路径无需再加引号
$backup = Read-Host "Backup directory"
python -B -X utf8 deploy/stack.py restore-test "$backup"
```

默认输出位置为 `~/DocPilotData/backups/`。一套完整备份包含 `database.dump`、`documents.tar` 和 `manifest.json`。保存备份时另记代码提交号和使用的配置，不记录密钥。

备份仅针对独立部署。请在低峰期执行，此时 API 暂停写入并短暂不可用，脚本在复制结束后重启 API 并等待健康检查。不要同时执行迁移、手工写库或多个备份任务。每次备份新建目录，含 PostgreSQL 自定义格式转储、各格式文档原件归档和校验清单。为兼容历史备份，清单仍使用 `pdfs` 和 `pdf_sha256` 字段，涵盖 PDF、DOCX、TXT、MD、Markdown、PNG、JPG 和 JPEG。没有完整清单的目录不能用于演练。

备份写入清单前、恢复演练读取原件后，脚本会把原件的 SHA-256 与数据库中上传时记录的指纹比对。缺少指纹的历史记录继续使用原有的文件清单、大小和归档校验。出现 `Document content differs from the upload record` 时，应保留原有可信备份，核对原件与数据库记录，避免用异常文件覆盖可用副本。新建及演练恢复的原件在 Linux 下仅向文件属主开放读写权限，已有文件的权限保持原样。

备份包含用户密码哈希、聊天内容和文档原文，未加密。请限制访问并加密保存异地副本，仅恢复来自可信来源的备份。部署凭证、证书和模型权重另行管理。当前命令按需运行，未设置定时任务或异地上传。

`restore-test` 创建空的临时 PostgreSQL 与文档卷，校验 SHA-256、表行数、向量数、迁移版本、文档大小及逐文件内容，再用应用账号读取向量表。演练结束时清理这次创建的临时项目。

## 恢复到独立站点

遇到误删或主站损坏时，保留旧卷并暂停向故障站写入。准备可信备份和相应版本的代码，检查模型和 Docker 可用空间。先演练，通过后再创建常驻恢复站。示例使用空闲的 8450 端口。

```powershell
python -B -X utf8 deploy/stack.py preflight
# 若当前机器没有匹配的镜像，先在对应版本的工作副本中构建
docker compose -p docpilot-stack --env-file deploy/stack.env.example -f deploy/compose.yaml build api ocr web
$backup = Read-Host "Backup directory"
python -B -X utf8 deploy/stack.py restore-test "$backup"
python -B -X utf8 deploy/stack.py restore-new "$backup" --port 8450
```

1. 记录终端打印的完整 `docpilot-recovery-…` 项目名和网址。每次执行都会另建一套卷、凭证和 CA，使用默认本地模型。核对恢复结果的表行数、向量数和迁移版本。若启动中断，已经创建的恢复项目会保留，请按项目名查看状态，避免重复恢复占用空间。
2. 用恢复项目名替换上面 `$dc` 中的项目名，导出 CA 时也改用独立文件名。核验后访问 [恢复站](https://localhost:8450/login)，用备份中的账号重新登录，抽查原件、历史引用、收藏笔记和新提问。
3. 确定使用哪一套数据后再开放写入。恢复站不自动切换到 8448，也不会合并备份之后的改动。只需演练时用 `restore-test` 即可。

```powershell
$project = Read-Host "Recovery project name"
python deploy/stack.py --project "$project" check
# 维护恢复站时，可将 check 替换为 paths、backup、stop 或 start
```

## 升级与回退

以下步骤针对 Git 工作副本。若使用源码压缩包，先保留当前代码和备份，解压新版本到另一目录。跳过 Git 命令，切换到新目录后核对 `paths` 并继续预检。相同的 `docpilot-stack` 项目名会复用原有数据卷，请勿并行启动两份主站。

1. 记录当前提交、模型模式、端口和目录设置。工作区存在未保存改动时先保留它们，确认当前分支跟踪预期的远端分支。结束上传及对话，安排短暂停机。
2. 执行上面的 **backup** 和 **restore-test**。首次从老版本升级时使用该版本手册中的备份目录。保留一份独立的加密副本。演练失败时先查明原因。
3. 在干净的工作副本中更新，核验新配置并启动。命令分步执行，任何错误都应停止后续操作。

```powershell
git status --short --branch
git rev-parse HEAD
git pull --ff-only
python -B -X utf8 deploy/stack.py preflight
python -B -X utf8 deploy/stack.py up
python -B -X utf8 deploy/stack.py check
```

4. 登录验证已有知识库、旧文件、原文引用和新上传任务。默认 `up` 会应用本地模型配置。原来使用 DeepSeek 时需重新运行[切换脚本](../docs/deepseek.md)并核对界面标识。
5. 若升级后无法正常使用，保留日志和当前卷。不要拿旧代码直接启动已经升级的数据库。用与备份兼容的版本在单独工作副本中构建镜像，再按[恢复到独立站点](#恢复到独立站点)验证升级前的数据。构建会更新本机共享的 `:local` 镜像标签，避免与其他构建并行。旧版若没有恢复命令，需要在验证兼容的版本中先演练。

## 本地 OCR

`deploy/stack.py up` 构建并启动 `ocr` 服务，首次构建需要下载 Poppler、Pillow、Tesseract 和中英文语言包。识别使用内部网络，不需要云端密钥。容器使用只读文件系统、64 MiB 临时内存盘和 768 MiB 内存限制。主机直接启动的开发 API 未连接该服务，需要识别时请使用 Docker 站点。

升级旧站点前先备份。迁移 `a5d794ca0911` 新增 `documents.ocr_pages`，保留原有文档和索引。若识别服务不可用，可通过下文的 `docker @dc ps -a` 查看状态，恢复后在任务中心重试。重新用默认 Compose 配置创建 API 会切回本地模型，需要使用 DeepSeek 时按切换说明重新启用。

## 后台任务运维

Web 上传的任务状态和进度保存在 `documents`，原件仍在文档卷。启动 API 前须执行数据库迁移。备份流程在停写阶段同时暂停工作线程，恢复时任务会按原有进度重新领取。同步上传仍可用于接口兼容和诊断。

已构建镜像并准备好本地模型后，运行 `python deploy/check_tasks.py`。脚本使用独立的临时 Compose 项目，关闭该项目的向量服务，发起同内容并发上传，取消一个任务，重启临时 API，再检查两个任务的恢复和向量进度。演练结束后只清理临时项目。

## 后端依赖与代码检查

运行本机 API、pytest、问答质量评测或浏览器测试前，在仓库根目录执行以下命令。建议使用干净的虚拟环境，pip 会保留环境里不相关的旧包。

```powershell
python -m venv backend/.venv
$python = ".\backend\.venv\Scripts\python.exe"
& $python -m pip install --require-hashes --only-binary=:all: -r backend/requirements-dev.txt
& $python -m pip check
& $python -m ruff check backend deploy
```

- `backend/requirements.in` 声明运行时依赖，`backend/requirements-dev.in` 声明额外的测试和检查工具。生产镜像只安装 `requirements.txt`。开发锁 `requirements-dev.txt` 引用同一份运行时锁，并保留 Windows 和 Linux 的条件依赖。
- 新增或修改依赖时编辑对应的 `.in` 文件，运行 `& $python -B deploy/lock_backend.py`。默认保留兼容的已锁版本。只在计划集中升级时加 `--upgrade`。直接固定的版本需要先在输入文件里修改。
- 检查两份 `.txt` 的版本与哈希变化，重新安装，按[验证步骤](../docs/verification.md)运行测试，将修改过的输入文件和锁文件一起提交。请勿手动修改生成的锁文件。
- `& $python -B deploy/lock_backend.py --check` 在临时目录重新解析并检查差异，不写回项目。生成和复核需要访问 PyPI 或已填充的 uv 缓存。Ruff 规则见仓库根目录的 `ruff.toml`。

## 阅读器资源

前端建议使用与 Docker 一致的 Node.js 24。执行 `npm ci` 后用 `npm run dev` 或 `npm run build`，自动从已锁定的 PDF.js 包复制 Worker、CMap 和字体到 `frontend/public/pdf-assets/`。这些是可再生成的静态文件，Git 忽略该目录。预览 PDF 无需第三方 CDN。

## 使用示例文档验证 API

按上文准备好开发环境和镜像后执行 `& $python -B -X utf8 deploy/check_api.py`。脚本会在独立项目中启动数据库、模型、OCR 和 API，核对 [OpenAPI 快照](../docs/openapi.json)，用两个一次性账号验证全部 39 个操作。它还检查越权请求、流式追问、删除文档后的历史引用和空库拒答。运行结束自动移除本次临时资源。测试不会向本机开发数据库写入样例账号。

如果新构建的依赖导致 OpenAPI 描述变化，先比较运行中的 `/openapi.json` 和仓库快照，检查差异后再更新文档。不同版本的 FastAPI 可能对上传字段给出不同的格式注解。

## 文档问答质量评测

准备本机模型及 `backend/requirements-dev.txt` 后，从仓库根目录执行以下命令。首次运行或后端改动后先构建 API 和 OCR 镜像。评测复用镜像，另建独立的数据库、账号、文档卷与本地模型服务，无需启动主站或配置 DeepSeek。

```powershell
docker compose -p docpilot-stack --env-file deploy/stack.env.example -f deploy/compose.yaml build api ocr
& $python -B -X utf8 -m unittest discover -s deploy/quality
& $python -B -X utf8 deploy/evaluate_rag.py --check
```

命令会打印报告路径。打开 `~/DocPilotData/reports/quality/<UTC 时间>/report.html` 查看逐题对照，同目录有 `results.json`。生成的文件仅在本机保留。[指标定义和实测结果](../docs/quality.md)说明了检查条件和局限。GitHub Actions 执行离线数据与计分测试，完整模型评测在本机运行。

## 索引与检索压测

在仓库根目录使用已安装后端开发依赖的 Python 运行 `python -B -X utf8 deploy/benchmark_rag.py`。需要 Docker 和 `pgvector/pgvector:pg17` 镜像。脚本新建临时数据库，使用合成文本和模拟向量，不调用模型。完成后自动停止并移除临时容器。

脚本统计 48 个短块的索引请求及 SQL 次数，验证两个请求同时写入同一块的结果，按 100、1,000、10,000 块分别执行单客户端和四客户端检索。最后只在测试库中建立 HNSW 索引，查看纯向量前 64 条是否包含低相似度原文。详见[压测口径和局限](../docs/quality.md#索引与并发检索压测)。

## 自动化验证

```powershell
$python = ".\backend\.venv\Scripts\python.exe"
& $python -B -X utf8 deploy/test_backend.py
& $python -B -X utf8 deploy/check_tasks.py
npm.cmd --prefix frontend ci --no-audit --no-fund
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run lint -- app scripts tests --max-warnings=0
# 端到端测试需要已构建的镜像、本机 Chrome、Node 24 和 backend/requirements-dev.txt
npm.cmd --prefix deploy/e2e ci --ignore-scripts --no-audit --no-fund
& $python -B -X utf8 deploy/stack.py e2e
```

浏览器测试默认使用本机端口 8449，可通过 `E2E_PORT` 修改。测试为两个阶段创建独立的临时 Compose 项目，先通过 Chrome 注册、上传 PDF、DOCX、TXT、Markdown、PNG 和混合扫描 PDF，检索并追问、验证联合问答、对比分析、原文引用和移动端管理，再从问答期间生成的备份恢复并校验。仅在测试浏览器中信任经过校验的服务器公钥。测试不会保留账号、文件和临时备份。

## 云端配置预检

当前配置默认仅本机可访问。下列命令只进行配置校验，示例域名无法用于申请公网证书。

```powershell
$env:PUBLIC_DOMAIN = "docs.example.invalid"
docker compose -p docpilot-cloud --env-file deploy/stack.env.example -f deploy/compose.yaml -f deploy/compose.public.yaml config --quiet
```

将来在指定服务器部署时，需先准备模型、DNS、备份策略和防火墙。仅在确认上线后使用真实域名和云端覆盖文件。该覆盖文件把本机端口替换为公网 TCP 80 和 443，由 Caddy 处理跳转及证书申请。数据库、推理服务、Web 和 API 均不单独发布宿主端口。生产环境还需验证域名解析、证书签发与续期、访问限制及异地恢复。这里没有配置任何云账号或远程服务器。
