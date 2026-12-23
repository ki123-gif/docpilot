# DocPilot 使用 DeepSeek

你只需要在自己的电脑上输入一次 API Key。不要把它放进聊天、截图、命令行参数或前端代码。密钥由运行中的 API 服务使用，站点内所有账号共用该服务和计费账户。请确认本机使用者可以把相关资料交给 DeepSeek 处理。

## 在现有的 Docker 站点开启

1. 登录 [DeepSeek 开放平台](https://platform.deepseek.com/api_keys)，创建 API Key，确认有可用余额。模型和计费标准见 [DeepSeek 官方说明](https://api-docs.deepseek.com/zh-cn/quick_start/pricing)。
2. 保持 Docker Desktop 运行。本机独立部署应已启动。如尚未部署或修改过代码，先按 [部署说明](../deploy/README.md) 构建并启动新版服务。
3. 在仓库根目录的交互式 PowerShell 中执行 `python -B -X utf8 deploy/deepseek.py`。已有 `backend/.venv` 的用户也可双击 [DeepSeek.cmd](../deploy/DeepSeek.cmd)。看到提示后粘贴密钥，输入时不会显示字符，按回车确认。启动器会在临时容器内向 [模型列表接口](https://api-docs.deepseek.com/api/list-models/) 验证账号和模型。默认不发送问答请求。预检失败时保持原服务。
4. 等待提示启用成功，打开 [Docker 聊天页](https://localhost:8448/chat)，已打开的页面请刷新。核验本地 CA 的方法见部署说明。进入有文档的知识库，在输入框下方确认显示 DeepSeek Flash 和云端处理提示。首次使用这个独立站点需注册账号。
5. 可用 [示例 PDF](demo/borrowing-guide.pdf) 询问“试用期员工的借阅期限是多久？”，核对第 2 页的 28 天原文。实际提问会消耗 API 额度。

**站点范围**　这个入口仅切换独立 Docker 站点。开发站点 `http://127.0.0.1:3000` 使用另一套后端与数据库。两边的账号和文件分开，切换同一站点内的生成模型不会重建库或覆盖 PDF。

## 切换、验证与回退

在项目根目录的 PowerShell 运行。一次只选一条命令。若未创建开发虚拟环境，把下列解释器路径换成 `python` 即可。Docker 版切换脚本只用 Python 标准库。

```powershell
# 与双击相同，默认使用 deepseek-flash
.\backend\.venv\Scripts\python.exe -B -X utf8 deploy\deepseek.py

# 使用 deepseek-v4-pro
.\backend\.venv\Scripts\python.exe -B -X utf8 deploy\deepseek.py --pro

# 自愿进行两次真实计费问答，通过后启用 Flash。也可与 --pro 组合
.\backend\.venv\Scripts\python.exe -B -X utf8 deploy\deepseek.py --sample

# 切回本地 Qwen，无需 API Key
.\backend\.venv\Scripts\python.exe -B -X utf8 deploy\deepseek.py --local
```

`--sample` 只用固定问题“试用期员工的借阅期限是多久？”及示例句“试用期员工的借阅期限为 28 天。”，连同系统提示和固定格式范例，分别请求普通和流式回答。它检查数字和摘录，不读取用户的知识库。账号预检成功只说明账号可访问该模型，无法保证余额充足或所有问答都成功。

切换时会短暂重建 API 和 Web 容器，请先结束正在进行的上传、索引和对话。脚本不把密钥写入项目或镜像，Compose 通过 secret 文件提供给 API。拥有本机 Docker 管理权限的人可能读取容器机密。常规 `deploy/stack.py up` 使用默认本地配置，重建后如需再次开启 DeepSeek，请重新运行启动器。使用新密钥前可在平台撤销旧密钥。

## 使用 3000 开发站点

仅对已配置的开发环境使用以下命令。保留本地数据库、向量模型和 Next.js。先结束正在运行的开发后端，确认本机 8001 端口空闲。在原来使用 `--example` 的开发环境执行以下命令，输入密钥后保持终端运行。

```powershell
.\backend\.venv\Scripts\python.exe -B -X utf8 backend\run_dev.py --example --deepseek
```

如需 Pro，在 `--deepseek` 后添加 `deepseek-v4-pro`。回退时用 Ctrl+C 停止该进程，再以原参数 `backend\run_dev.py --example` 启动。示例启动器每次重启使用新的临时 JWT 签名密钥，已有账号需要重新登录。使用自有配置的开发环境应沿用原有启动参数，仅追加 `--deepseek`。

## 数据和异常处理

- PDF 提取、文本切分、向量编码、pgvector 检索和聊天记录仍在本机处理。模型接收本轮问题、触发追问规则时的相关历史问题，以及检索命中的文本片段。短文档有可能全部命中。上传前请确认文档允许云端处理。
- 只有生成请求和账号预检使用 DeepSeek 凭证。生成请求固定访问官方 HTTPS 地址，不跟随重定向。使用[结构化 JSON 输出](https://api-docs.deepseek.com/zh-cn/guides/json_mode)，关闭思考模式，保持 DocPilot 的逐字引用核验与 SSE 预览。
- 聊天页默认使用「文档问答」。常见问候、致谢和“你是什么模型”等完整短句由应用本地回答，无需付费调用。明确查原话的问题在本地找到可直接引用的原句时，也无需调用 DeepSeek。其余文档问题在空库或证据不足时会拒答。更换生成模型不会自动提高检索召回率。没有找到片段时，请先检查文档状态和索引。
- 选择「自由聊天」后，生成请求会把本条消息和最多两轮连续自由聊天记录发给 DeepSeek，按量计费。该模式不检索 PDF，不附带文档问答记录。请勿在输入框粘贴不允许发送到云端的内容。
- 上传后的自动要点、章节识别、全文提问和推荐问题提取在本地完成。只有明确确认「生成 AI 摘要」时，才会将「全文要点」中的最多 8 段原文发给 DeepSeek 进行一次提炼，短文档可能包含全部文字。此结果保留在当前阅读面板，重新生成会重新计费。点击推荐问题只会填入输入框，按发送后才进入问答流程。
- 如果提示密钥无效、余额不足或频率限制，先检查开放平台的账号和额度。已打开的旧页面若检测到模型变更会要求刷新，避免按旧配置发送问题。云端报错时不会静默换模型或重复计费重试。
