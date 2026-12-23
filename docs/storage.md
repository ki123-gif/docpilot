# 目录与数据保管

[首页](../README.md) · [安装与升级](../deploy/README.md) · [备份与恢复](../deploy/README.md#数据备份和恢复演练)

## 先看实际路径

在仓库根目录运行 `python -B -X utf8 deploy/stack.py paths`。它显示启动脚本将使用的路径和卷名，不读取用户文档。正在运行的容器继续使用创建时的挂载，直到重新创建。

| 数据 | 新安装的默认位置 | 维护方法 |
| --- | --- | --- |
| Qwen 权重 | `~/DocPilotData/models/` | 两份 GGUF，只读挂载到推理容器的 `/models` |
| Windows 原生 llama.cpp | `~/DocPilotData/bin/` | 保留可执行文件及所需 DLL。使用 Docker 时无需安装 |
| 本机开发 API 原件 | `~/DocPilotData/dev/documents/` | 必须与对应的开发数据库一起维护 |
| Docker 站点原件 | `docpilot-stack_documents` 卷 | 对应 API 的 `/data/documents`，通过联合备份保存 |
| 账号、任务、向量、对话、收藏和笔记 | `docpilot-stack_postgres` 卷 | 不单独拷贝运行中的数据库目录 |
| 数据库口令和 JWT 密钥 | 项目专属的 `admin-key`、`db-key`、`jwt-key` 卷 | 自动初始化，保留原卷，禁止提交 |
| Caddy 证书及配置 | 项目专属的 `certificates`、`caddy-config` 卷 | 只导出公开的 CA 证书 |
| 新备份 | `~/DocPilotData/backups/<UTC 时间>-<随机后缀>/` | 一个目录为一套，保留清单、转储和归档 |
| 质量报告 | `~/DocPilotData/reports/quality/<UTC 时间>/` | 合成数据，HTML 与 JSON 可重新生成 |

`~` 表示运行脚本的用户主目录。选择其他磁盘时，在同一终端设置 `$env:DOCPILOT_HOME = 'D:\DocPilotData'`，然后执行安装和预检。每次打开新终端都需使用一致的设置。目录应位于仓库之外，限制本机其他账号访问，避免同步到公开网盘。容器的命名卷由 Docker 管理，修改这个变量不会迁移它们。

## 从旧目录过渡

- **模型**。运行下面的命令会先校验两份文件，按原名复制，再核对副本。相同文件可重复安装，遇到不同内容会停止。原目录继续保留，约需额外 1.2 GiB。
- **开发原件**。存在 `backend/storage/documents` 时继续使用它，避免旧数据库失去原件。需要迁移时先停止开发 API，备份开发库和原件，把完整目录复制到受限目录，核对文件清单、大小与 SHA-256，再设置 `DOCUMENT_STORAGE_DIR` 为绝对路径并重启开发 API。抽查旧文档能打开和检索后再安排旧副本的保留期限。Docker 站点备份命令不覆盖开发库。
- **备份与历史快照**。既有 `deploy/backups` 下的备份可以直接按完整路径演练。迁移时整套复制，在新位置运行 `restore-test`，通过后再按保留策略处理旧副本。`deploy/local` 下的本机文件、旧代码快照、证书和测试报告不属于发行包。
- **开发二进制**。原生启动器优先使用 `LLAMA_SERVER` 指定的程序，否则查找外部 `bin/llama-server.exe`，最后兼容 `backend/storage/llama-b13412/llama-server.exe`。

```powershell
python -B -X utf8 deploy/stack.py install-models .\backend\storage\models
python -B -X utf8 deploy/stack.py paths
python -B -X utf8 deploy/stack.py preflight
```

## 路径优先级

1. `MODEL_DIR` 直接指定模型文件夹，支持绝对路径或相对于 `deploy/` 的路径。`install-models` 总是安装到数据根目录下的 `models`，不会改写自定义来源。
2. 显式指定 `DOCPILOT_HOME` 时，优先使用其 `models` 子目录，缺失文件会报错。
3. 两个变量都未指定时，若默认外部目录下的权重不全，脚本会回退到已存在的 `backend/storage/models`。

以上变量在主机终端设置。部署脚本使用 [stack.env.example](../deploy/stack.env.example) 中的非敏感默认值，不加载开发用的根目录 `.env`。直接调用 Docker Compose 不会执行 Python 的目录探测，须显式设置 `MODEL_DIR` 或 `DOCPILOT_HOME`，否则沿用旧模型目录。开发 API 可通过环境变量或开发用的 `.env` 指定 `DOCUMENT_STORAGE_DIR`。

## 分发前

用 `git status --short` 核对清单，暂存后执行 `python deploy/check_repo.py` 检查 Git 索引。发布已提交的版本时可用 `git archive --format=zip -o ../DocPilot-source.zip HEAD`。不要直接压缩整个工作目录，Git 忽略规则无法保护普通文件夹压缩包中的本机数据。
