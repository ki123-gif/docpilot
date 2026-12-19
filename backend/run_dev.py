"""Run the local API on a port that does not conflict with Windows print services."""

import argparse
import os
import secrets

import uvicorn

from app.core.config import PROJECT_ROOT, Settings, get_settings


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--example",
        action="store_true",
        help="Use .env.example and an ephemeral JWT key for a local smoke test.",
    )
    parser.add_argument("--deepseek", choices=["deepseek-flash", "deepseek-v4-pro"],
                        nargs="?", const="deepseek-flash", help="Prompt for the DeepSeek key")
    parser.add_argument("--sample", action="store_true", help="Check two billable demo requests")
    args = parser.parse_args()
    if args.sample and not args.deepseek:
        parser.error("--sample requires --deepseek")
    if args.deepseek:
        import getpass
        import sys
        if not sys.stdin.isatty():
            parser.error("Use an interactive terminal")
        print("DeepSeek receives questions, related history and excerpts. API calls are billed.")
        print("The key will be checked with the official DeepSeek model list.")
        if args.sample:
            print("This will send two billable sample requests about the 28-day library policy.")
        key = getpass.getpass("DeepSeek API key: ").strip()
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            parser.error("Invalid API key format")
    if args.example:
        Settings.model_config["env_file"] = PROJECT_ROOT / ".env.example"
        os.environ["JWT_SECRET_KEY"] = secrets.token_hex(32)
        os.environ["SQLALCHEMY_ECHO"] = "false"
        if Settings().postgres_host not in {"127.0.0.1", "localhost", "::1"}:
            parser.error("Example mode requires local PostgreSQL.")
    if args.deepseek:
        from pydantic import SecretStr
        from app.services.deepseek_check import preflight

        # Keep the interactive key out of the PDF worker's inherited environment.
        settings = get_settings()
        settings.llm_provider = "deepseek"
        settings.deepseek_model = args.deepseek
        settings.deepseek_api_key = SecretStr(key)
        preflight(args.sample)
    uvicorn.run("app.main:app", host="127.0.0.1", port=8001, access_log=False)


if __name__ == "__main__":
    main()
