"""Switch the running local DocPilot Docker deployment. No key on the command line."""

import argparse
import getpass
import subprocess
import sys

from stack import health, stack


OVERLAY = ("-f", "compose.deepseek.yaml")


def apply(run, cloud):
    files = OVERLAY if cloud else ()
    # Force recreation even when only the environment-sourced secret changed.
    run(*files, "up", "--no-deps", "--no-build", "--force-recreate",
        "--wait", "--wait-timeout", "120", "api", "web")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--local", action="store_true", help="Return to local Qwen")
    group.add_argument("--pro", action="store_true", help="Use DeepSeek V4 Pro instead of Flash")
    parser.add_argument("--sample", action="store_true", help="Run two billable demo requests before switching")
    args = parser.parse_args()
    if args.local and args.sample:
        parser.error("--sample requires DeepSeek")

    run = stack()
    port = run("port", "edge", "443", stdout=subprocess.PIPE).stdout.decode().strip()
    if not port.startswith("127.0.0.1:"):
        raise SystemExit("请先启动本机 Docker 部署，端口须绑定 127.0.0.1。")
    if not args.local:
        if not sys.stdin.isatty():
            parser.error("请使用本机交互式终端输入密钥。")
        model = "deepseek-v4-pro" if args.pro else "deepseek-flash"
        print(f"即将为本机 Docker 站点的所有账号启用 {model}。")
        print("问题、相关历史问题与检索片段将交给 DeepSeek 处理，按 API 用量计费。")
        print("输入密钥后会向 DeepSeek 官方接口查询可用模型。密钥不会写入项目文件。")
        if args.sample:
            print("还将使用公开的 28 天借阅样例进行两次计费问答，分别检查普通与流式响应。")
        key = getpass.getpass("DeepSeek API Key（输入隐藏，回车确认）: ").strip()
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            parser.error("密钥格式无效，未切换。")
        # The Compose secret is mounted in the API only. Never add it to build args.
        run = stack(extra_env={"DOCPILOT_DEEPSEEK_KEY": key, "DOCPILOT_DEEPSEEK_MODEL": model})
        probe = ["python", "-m", "app.services.deepseek_check"]
        if args.sample:
            probe.append("--sample")
        try:
            run(*OVERLAY, "run", "--rm", "--no-deps", "-T", "api", *probe)
        except subprocess.CalledProcessError:
            raise SystemExit("预检未通过，原服务未切换。请检查 API 密钥、账号和网络。") from None

    apply(run, not args.local)
    site = health(stack(), int(port.rsplit(":", 1)[1]))
    print("已启用", "本地模型" if args.local else model)
    print("刷新聊天页即可使用", site + "/chat")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit("已取消。") from None
    except subprocess.CalledProcessError:
        raise SystemExit("请检查 Docker Desktop 和部署状态，必要时运行 deploy/deepseek.py --local。") from None
