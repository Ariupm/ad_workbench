"""Isolated, noninteractive, schema-constrained Codex reviews. No local fallback."""
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


class ReviewError(RuntimeError):
    """Public message, deliberately never the CLI logs, prompt, or model output."""


# Keep the user's ChatGPT login via their home directory. Do not inherit
# database, MCP, ad-account, API-key, or parent Codex session variables.
_ENV = frozenset((
    "SYSTEMROOT WINDIR LOCALAPPDATA APPDATA TEMP TMP HOME USERPROFILE HOMEDRIVE "
    "HOMEPATH PATH PATHEXT COMSPEC CODEX_HOME LANG LC_ALL PROGRAMDATA PROGRAMFILES "
    "PROGRAMFILES(X86) PROGRAMW6432 SYSTEMDRIVE"
).split())
_DISABLED = (
    "shell_tool", "unified_exec", "multi_agent", "multi_agent_v2", "apps",
    "plugins", "hooks", "browser_use", "computer_use", "in_app_browser",
    "image_generation", "view_image", "skill_search", "workspace_dependencies",
)


def _timeout():
    try:
        seconds = float(os.environ.get("AMAZON_ADS_CODEX_TIMEOUT", "600"))
        if math.isfinite(seconds) and seconds > 0:
            return seconds
    except ValueError:
        pass
    raise ReviewError("AMAZON_ADS_CODEX_TIMEOUT 应为正数，单位为秒。")


def _failure(result):
    # --json uses JSONL for events. Only use the text for classification.
    diagnostic = (result.stderr + b"\n" + result.stdout).lower()
    def mentions(*keys):
        return any(key in diagnostic for key in keys)
    if mentions(b"not logged in", b"please login", b"please log in", b"unauthorized",
                b"401 ", b"refresh_token", b"authentication failed", b"sign in again"):
        return "Codex 登录不可用。请在运行分析的本机账户下重新执行 codex login。"
    if mentions(b"usage limit", b"rate limit", b"quota", b"429 "):
        return "Codex 当前额度或调用频率受限，请稍后重试。"
    if mentions(b"invalid schema", b"invalid_json_schema", b"invalid response_format"):
        return "Codex 未接受本次输出结构，请检查分析模块与 CLI 的兼容性。"
    if mentions(b"context_length_exceeded", b"context window", b"context length",
                b"too many input tokens", b"prompt is too long"):
        return "本次数据超出 Codex 的上下文容量，未截断数据或生成部分结论。"
    if mentions(b"unknown feature", b"unexpected argument", b"unrecognized subcommand"):
        return "本机 Codex CLI 不支持所需的只读分析参数，请检查 CLI 版本。"
    if mentions(b"network", b"connection", b"connect error", b"timed out", b"stream disconnected",
                b"dns error", b"error sending request", b"service unavailable"):
        return "Codex 服务连接失败，请检查网络并重试。"
    return "Codex 未完成综合判断，请检查本机 Codex CLI 登录状态及服务可用性。"


def _cli_command(*, windows=None):
    """Resolve the deployment account's CLI, including npm-only Windows logons."""
    if windows is None:
        windows = os.name == "nt"
    binary = shutil.which("codex.exe" if windows else "codex")
    if binary:
        return [binary]
    if windows:
        # A scheduled logon may have npm on PATH without the desktop app's
        # private bin directory. Use the package entry point, never cmd.exe.
        shim = shutil.which("codex.cmd")
        node = shutil.which("node.exe")
        if shim and node:
            entry = Path(shim).parent / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
            if entry.is_file():
                return [node, str(entry)]
    return []


def request(prompt: str, schema: dict) -> dict:
    """Use an ephemeral, read-only CLI in a unique directory for each request."""
    cli = _cli_command()
    if not cli:
        raise ReviewError("未找到本机 Codex CLI，请确认已安装且可从 PATH 启动。")
    timeout = _timeout()
    env = {k:v for k,v in os.environ.items() if k.upper() in _ENV}
    try:
        with tempfile.TemporaryDirectory(prefix="ad-codex-") as folder:
            spec = Path(folder) / "schema.json"
            reply = Path(folder) / "reply.json"
            spec.write_text(json.dumps(schema, ensure_ascii=False, allow_nan=False), "utf-8")
            args = [*cli, "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check",
                    "--sandbox", "read-only", "--color", "never", "--json",
                    "-c", 'approval_policy="never"', "-c", 'web_search="disabled"',
                    "-c", "project_doc_max_bytes=0", "-c", 'model_reasoning_effort="medium"']
            for feature in _DISABLED:
                args.extend(["--disable", feature])
            args.extend(["--output-schema", str(spec), "--output-last-message", str(reply), "-"])
            result = subprocess.run(
                args, input=prompt.encode("utf-8"), cwd=folder, env=env, timeout=timeout,
                capture_output=True, shell=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if result.returncode or not reply.is_file():
                raise ReviewError(_failure(result))
            # A successful model turn must contain only an answer, never tool work.
            for line in result.stdout.splitlines():
                if line.lstrip().startswith(b"{"):
                    event = json.loads(line)
                    if event.get("type") in ("turn.failed", "error"):
                        raise ReviewError(_failure(result))
                    if event.get("item", {}).get("type") in (
                        "command_execution", "mcp_tool_call", "file_change", "web_search",
                        "collab_tool_call", "dynamic_tool_call",
                    ):
                        raise ReviewError("Codex 返回了外部操作记录，已停止分析。")
            data = json.loads(reply.read_text("utf-8-sig"))
            if not isinstance(data, dict) or not all(k in data for k in schema.get("required", ())):
                raise ReviewError("Codex 返回的判断字段不完整，请重试。")
            return data
    except subprocess.TimeoutExpired:
        raise ReviewError("Codex 综合判断超时，请重试或调整 AMAZON_ADS_CODEX_TIMEOUT。") from None
    except (ValueError, AttributeError, TypeError):
        raise ReviewError("Codex 未返回可解析的结构化判断，请重试。") from None
    except (OSError, subprocess.SubprocessError):
        raise ReviewError("Codex CLI 运行失败，请检查本机程序和临时目录权限。") from None
