# DocPilot 本地部署与运维

以下命令从仓库根目录运行，使用 PowerShell。需要 Docker Desktop 的 Linux 容器、支持 `!override` 的 Compose 和 Python 3.11+。后端镜像使用 Python 3.14，前端镜像使用 Node 24。仓库根目录的 `docker-compose.yml` 仍用于本机开发数据库。

需要使用云端模型时，请先启动本机部署，再按 [DeepSeek 切换与回退](../docs/deepseek.md) 操作。默认配置保留本地推理，云端覆盖文件只给 API 容器增加出站网络和密钥挂载。

## 本地 OCR

`deploy/stack.py up` 构建并启动 `ocr` 服务，首次构建需要下载 Poppler、Pillow、Tesseract 和中英文语言包。识别使用内部网络，不需要云端密钥。容器使用只读文件系统、64 MiB 临时内存盘和 768 MiB 内存限制。主机直接启动的开发 API 未连接该服务，需要识别时请使用 Docker 站点。

升级旧站点前先备份。迁移 `a5d794ca0911` 新增 `documents.ocr_pages`，保留原有文档和索引。若识别服务不可用，可通过下文的 `docker @dc ps -a` 查看状态，恢复后在任务中心重试。重新用默认 Compose 配置创建 API 会切回本地模型，需要使用 DeepSeek 时按切换说明重新启用。

## 后台任务运维

Web 上传的任务状态和进度保存在 `documents`，原件仍在文档卷。启动 API 前须执行数据库迁移。备份流程在停写阶段同时暂停工作线程，恢复时任务会按原有进度重新领取。同步上传仍可用于接口兼容和诊断。

已构建镜像并准备好本地模型后，运行 `python deploy/check_tasks.py`。脚本使用独立的临时 Compose 项目，关闭该项目的向量服务，发起同内容并发上传，取消一个任务，重启临时 API，再检查两个任务的恢复和向量进度。演练结束后只清理临时项目。

## 从干净的工作副本启动

仓库不带模型文件。将 [Qwen3-0.6B Q8_0](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/blob/main/Qwen3-0.6B-Q8_0.gguf) 与 [Qwen3-Embedding-0.6B Q8_0](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF/blob/main/Qwen3-Embedding-0.6B-Q8_0.gguf) 下载到 `backend/storage/models`，核对下面的 SHA-256。已有文件且摘要匹配时可以直接使用。不要把权重、用户上传物或凭证放入版本控制。

运行 Docker 版的 `up`、`check`、`backup` 和 `restore-test` 只需要主机上的 Python 标准库和 Docker。下面示例沿用已有虚拟环境。尚未创建时可以先在仓库根目录执行以下命令。

```powershell
if (-not (Test-Path .\backend\.venv\Scripts\python.exe)) {
    py -3.14 -m venv backend\.venv
}
Get-FileHash -Algorithm SHA256 .\backend\storage\models\*.gguf
docker compose version
```

在 Windows PowerShell 中若 `py` 不可用，可将其替换为已有 Python 解释器路径并去掉 `-3.14`。

## 后端依赖与代码检查

运行本机 API、pytest、问答质量评测或浏览器测试前，在仓库根目录执行以下命令。建议使用干净的虚拟环境，pip 会保留环境里不相关的旧包。

```powershell
$python = ".\backend\.venv\Scripts\python.exe"
& $python -m pip install --require-hashes --only-binary=:all: -r backend/requirements-dev.txt
& $python -m pip check
& $python -m ruff check backend deploy
```

- `backend/requirements.in` 声明运行时依赖，`backend/requirements-dev.in` 声明额外的测试和检查工具。生产镜像只安装 `requirements.txt`。开发锁 `requirements-dev.txt` 引用同一份运行时锁，并保留 Windows 和 Linux 的条件依赖。
- 新增或修改依赖时编辑对应的 `.in` 文件，运行 `& $python -B deploy/lock_backend.py`。默认保留兼容的已锁版本。只在计划集中升级时加 `--upgrade`。直接固定的版本需要先在输入文件里修改。
- 检查两份 `.txt` 的版本与哈希变化，重新安装，按[验证步骤](../docs/verification.md)运行测试，将修改过的输入文件和锁文件一起提交。请勿手动修改生成的锁文件。
- `& $python -B deploy/lock_backend.py --check` 在临时目录重新解析并检查差异，不写回项目。生成和复核需要访问 PyPI 或已填充的 uv 缓存。Ruff 规则见仓库根目录的 `ruff.toml`。

## 本地启动

确认 `backend/storage/models` 下有两个 GGUF 文件。模型只读挂载，构建镜像不会下载或复制权重。

| 文件名 | 本次验收的 SHA-256 |
| --- | --- |
| Qwen3-0.6B-Q8_0.gguf | `9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031` |
| Qwen3-Embedding-0.6B-Q8_0.gguf | `06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439` |

```powershell
$python = ".\backend\.venv\Scripts\python.exe"
# 如默认 PyPI 连接不稳定，可仅在当前终端设置备用 HTTPS 源
$env:PYTHON_INDEX = "https://pypi.tuna.tsinghua.edu.cn/simple"
& $python -B -X utf8 deploy/stack.py up
& $python -B -X utf8 deploy/stack.py check
```

`up` 构建镜像、启动服务、执行 Alembic 迁移和 HTTPS 验收。首次启动请注册新账号。项目 `docpilot-stack` 有独立的数据库、文档、凭证及证书卷，开发环境的账号和文档 不会自动迁移。默认仅发布 `127.0.0.1:8448`。在 [登录页](https://localhost:8448/login) 使用域名 localhost，证书按这个域名签发。原来的 [开发页面](http://127.0.0.1:3000/login) 可以同时运行。

Caddy 本地 CA 不会自动加入 Windows 信任库。浏览器可能提示证书不受信任。可先使用 `check` 命令验证，脚本只在本次连接中使用此部署的公开 CA 证书，并验证域名。若需要日常使用，请先按本机证书管理要求核验并信任该 CA。不要忽略浏览器的证书警告或导出 CA 私钥。以下命令只导出公开证书到 Git 忽略的目录。

```powershell
$dc = @("compose", "-p", "docpilot-stack", "--env-file", "deploy/stack.env.example", "-f", "deploy/compose.yaml")
New-Item -ItemType Directory -Path deploy/local -Force | Out-Null
docker @dc cp edge:/data/caddy/pki/authorities/local/root.crt deploy/local/docpilot-ca.crt
Get-FileHash deploy/local/docpilot-ca.crt -Algorithm SHA256
docker @dc ps -a
docker @dc logs --tail 30 api
& $python -B -X utf8 deploy/stack.py stop
```

`stop` 保留卷。重新运行 `up` 即可启动。请勿对正式数据卷执行删除操作。启动完成后 `keys` 和 `migrate` 正常以状态码 0 退出。其余七个服务应在运行。

## 配置和日志

- `stack.env.example` 仅保存非敏感默认值。通过终端变量覆盖 `HTTPS_PORT`、`MODEL_DIR`、`TOKEN_MINUTES` 和 `PYTHON_INDEX`。相对路径以 deploy 目录为基准。脚本显式指定 Compose 环境文件，容器不挂载根目录的开发环境文件。
- 初始化任务给新部署单独生成数据库管理密码、应用密码和 JWT 签名密钥。口令文件保存在各自的 Docker 卷。API 使用权限受限的 `docpilot_app`。正常重启复用已有凭证。
- 外部入口提供页面、同源 `/gateway`、`/health` 和 `/health/db`。直接的 `/api/*` 被拦截。FastAPI 的 `/docs` 在容器内检查。Caddy 将流式回答转发到浏览器。
- 每个容器使用 Docker local 日志驱动，单文件 10 MB，最多 3 个文件。API 的 JSON 访问日志包含请求编号、UTC 时间、方法、路由模板、HTTP 状态、完成标记和耗时。数据库异常的访问事件另含异常类别，SQLAlchemy 隐藏绑定参数。排查时可提供请求编号，不要分享完整日志、数据库备份或密钥。参考 [OWASP 日志指南](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html)。

## 阅读器资源

前端建议使用与 Docker 一致的 Node.js 24。执行 `npm ci` 后用 `npm run dev` 或 `npm run build`，自动从已锁定的 PDF.js 包复制 Worker、CMap 和字体到 `frontend/public/pdf-assets/`。这些是可再生成的静态文件，Git 忽略该目录。预览 PDF 无需第三方 CDN。

## 数据备份和恢复演练

```powershell
& $python -B -X utf8 deploy/stack.py backup
# 将下面的目录替换为上一步打印的备份目录
& $python -B -X utf8 deploy/stack.py restore-test "deploy/backups/<备份目录>"
```

备份仅针对独立部署。请在低峰期执行，此时 API 暂停写入并短暂不可用，脚本在复制结束后重启 API 并等待健康检查。不要同时执行迁移、手工写库或多个备份任务。每次备份新建目录，含 PostgreSQL 自定义格式转储、各格式文档原件归档和校验清单。为兼容历史备份，清单仍使用 `pdfs` 和 `pdf_sha256` 字段，涵盖 PDF、DOCX、TXT、MD、Markdown、PNG、JPG 和 JPEG。没有完整清单的目录不能用于演练。

备份写入清单前、恢复演练读取原件后，脚本会把原件的 SHA-256 与数据库中上传时记录的指纹比对。缺少指纹的历史记录继续使用原有的文件清单、大小和归档校验。出现 `Document content differs from the upload record` 时，应保留原有可信备份，核对原件与数据库记录，避免用异常文件覆盖可用副本。新建及演练恢复的原件在 Linux 下仅向文件属主开放读写权限，已有文件的权限保持原样。

备份包含用户密码哈希、聊天内容和文档原文，未加密。请限制访问并加密保存异地副本，仅恢复来自可信来源的备份。部署凭证、证书和模型权重另行管理。当前命令按需运行，未设置定时任务或异地上传。

`restore-test` 创建空的临时 PostgreSQL 与文档卷，校验 SHA-256、表行数、向量数、迁移版本、文档大小及逐文件内容，再用应用账号读取向量表。演练结束时清理这次创建的临时项目。该命令不会覆盖正在使用的数据，灾难切换需在单独部署上进行。

## 使用示例文档验证 API

已有镜像后执行 `& $python -B -X utf8 deploy/check_api.py`。脚本会在独立项目中启动数据库、模型、OCR 和 API，核对 [OpenAPI 快照](../docs/openapi.json)，用两个一次性账号验证全部 39 个操作。它还检查越权请求、流式追问、删除文档后的历史引用和空库拒答。运行结束自动移除本次临时资源。测试不会向本机开发数据库写入样例账号。

如果新构建的依赖导致 OpenAPI 描述变化，先比较运行中的 `/openapi.json` 和仓库快照，检查差异后再更新文档。不同版本的 FastAPI 可能对上传字段给出不同的格式注解。

## 文档问答质量评测

准备本机模型及 `backend/requirements-dev.txt` 后，从仓库根目录执行以下命令。首次运行或后端改动后先构建 API 和 OCR 镜像。评测复用镜像，另建独立的数据库、账号、文档卷与本地模型服务，无需启动主站或配置 DeepSeek。

```powershell
docker compose -p docpilot-stack --env-file deploy/stack.env.example -f deploy/compose.yaml build api ocr
& $python -B -X utf8 -m unittest discover -s deploy/quality
& $python -B -X utf8 deploy/evaluate_rag.py --check
```

命令会打印报告路径。打开 `deploy/local/quality/<UTC 时间>/report.html` 查看逐题对照，同目录有 `results.json`。生成的文件仅在本机保留。[指标定义和实测结果](../docs/quality.md)说明了检查条件和局限。GitHub Actions 执行离线数据与计分测试，完整模型评测在本机运行。

## 索引与检索压测

在仓库根目录使用已安装后端开发依赖的 Python 运行 `python -B -X utf8 deploy/benchmark_rag.py`。需要 Docker 和 `pgvector/pgvector:pg17` 镜像。脚本新建临时数据库，使用合成文本和模拟向量，不调用模型。完成后自动停止并移除临时容器。

脚本统计 48 个短块的索引请求及 SQL 次数，验证两个请求同时写入同一块的结果，按 100、1,000、10,000 块分别执行单客户端和四客户端检索。最后只在测试库中建立 HNSW 索引，查看纯向量前 64 条是否包含低相似度原文。详见[压测口径和局限](../docs/quality.md#索引与并发检索压测)。

## 自动化验证

```powershell
# 原有开发环境的 PostgreSQL、迁移和本地模型服务需已就绪
$env:DOCPILOT_TEST_MODELS = "1"
& $python -B -X utf8 -m pytest -q --tb=short -p no:cacheprovider backend/tests
npm.cmd --prefix frontend run lint
# 端到端测试需要已构建的镜像、本机 Chrome、Node 20+ 和 backend/requirements-dev.txt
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
