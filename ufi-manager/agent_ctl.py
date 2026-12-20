#!/usr/bin/env python3
"""
Lightweight Codex-Style AI Agent & Multi-Provider OpenAI-Compatible LLM Engine
for UFI103S_V02 (MSM8916 Debian 12, 372MB RAM / ARM64).

Design Goals:
  - Pure Python stdlib + aiohttp (ZERO Node.js, 0 MB idle RAM overhead).
  - Swappable LLM Providers stored in SQLite `ai_providers` (DeepSeek Official,
    ChatGPT/GPT Relay, or any OpenAI-compatible API; secrets never written to Git).
  - Selectable Model + Reasoning Effort (`off` | `low` | `medium` | `high`) with
    model-aware payload mapping (DeepSeek `thinking`/`reasoning_effort`, OpenAI
    `reasoning_effort`, plus graceful auto-fallback if a model rejects reasoning params).
  - Codex-like agentic tool-calling loop (`run_shell`, `read_file`, `write_file`,
    `edit_file`, `list_dir`) enforcing MSM8916 hardware safety redlines and automatic
    Git snapshots under `/opt/ufi-automations`.
  - Context persistence + `/compact` summarization to keep API costs tiny.
"""
import asyncio
import datetime
import json
import os
import re
import ssl
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from system_ctl import exec_shell_command

AUTOMATIONS_DIR = "/opt/ufi-automations"
BLOCKED_PATH_PATTERNS = (
    "/sys/class/leds/mmc0",
    "/sys/kernel/debug/regmap",
    "/dev/mmcblk0",
)

EXTRA_SHELL_DENY = (
    re.compile(r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*\s+/\s*$"),
    re.compile(r"\bmkfs\b"),
    re.compile(r"\bdd\s+.*of=/dev/mmcblk0"),
)

AGENT_SYSTEM_PROMPT = """你是运行在高通 MSM8916 (UFI103S_V02, Debian 12 ARM64, 372MB 内存) 随身棒子上的轻量级 AI 运维与自动化助手（UFI-Agent / Codex 模式）。

核心路径与约定：
- 自动化配置目录：`/opt/ufi-automations/config/`（已初始化 Git 仓库，修改文件后会自动快照提交）
  - 行情监控、价格报警、SGOV 除息提醒配置：`/opt/ufi-automations/config/market_watch.json`
  - AI 科技前沿新闻源与关键词配置：`/opt/ufi-automations/config/news_feeds.json`
- 本机管理命令：`/usr/local/bin/ufi-cli`（可查状态、发短信、发通知等）
- Web 管理服务代码：`/opt/ufi-manager/`（systemd 服务名 `ufi-manager`，一般无需轻易改动，除非用户明确要求）
- 重任务串行锁：`/tmp/ufi-heavy.lock`（所有耗时脚本请避让或加 flock）
- 严禁触碰的硬件红线：`/sys/class/leds/mmc0::/*`（误写会导致内核 panic）、QFPROM `0x00..0xBF`、`/sys/kernel/debug/regmap/0-00/registers`。

工作原则：
1. 修改任何配置文件前，先用 `read_file` 查看现有内容，再用 `edit_file` 或 `write_file` 精准更新，确保 JSON 语法严格合法。
2. 操作完成后简要核验结果，并用简洁清晰的中文向用户汇报做了哪些改动及生效方式。
3. 严禁泄露或把 API Key、Cookie、密码写入任何会被备份或提交的明文文档。"""

AGENT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "run_shell",
            "description": "在棒子本机执行单条 Linux Shell 命令（只读排查、检查服务、验证脚本、运行 ufi-cli 等）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "要执行的 bash 命令"},
                    "cwd": {"type": "string", "description": "工作目录，默认 /opt/ufi-automations"},
                    "timeout": {"type": "integer", "description": "超时秒数（5~45，默认 25）"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "读取棒子上的文本文件（带行号），适合查看配置文件、脚本或日志。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "文件绝对路径"},
                    "start_line": {"type": "integer", "description": "起始行号（从 1 开始，默认 1）"},
                    "end_line": {"type": "integer", "description": "结束行号（默认 200）"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "对文本文件进行精确查找替换（比整文件重写更安全省 token）。修改 /opt/ufi-automations 下文件会自动 Git 快照。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "文件绝对路径"},
                    "old_text": {"type": "string", "description": "文件中现有的精确片段"},
                    "new_text": {"type": "string", "description": "替换后的新片段"},
                },
                "required": ["path", "old_text", "new_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "创建或覆盖写入文本文件（自动创建父目录）。修改 /opt/ufi-automations 下文件会自动 Git 快照。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "文件绝对路径"},
                    "content": {"type": "string", "description": "完整文本内容"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "列出指定目录下的文件和子目录。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "目录绝对路径，默认 /opt/ufi-automations"},
                },
            },
        },
    },
]


def _normalize_base_url(url: str) -> str:
    u = (url or "").strip().rstrip("/")
    if not u:
        return ""
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    return u


def _chat_endpoint(base_url: str) -> str:
    u = _normalize_base_url(base_url)
    if u.endswith("/chat/completions"):
        return u
    if u.endswith("/v1") or "api.deepseek.com" in u:
        return f"{u}/chat/completions"
    return f"{u}/v1/chat/completions"


def _models_endpoint(base_url: str) -> str:
    u = _normalize_base_url(base_url)
    if u.endswith("/chat/completions"):
        u = u[: -len("/chat/completions")]
    if u.endswith("/v1") or "api.deepseek.com" in u:
        return f"{u}/models"
    return f"{u}/v1/models"


def _mask_key(key: str) -> str:
    k = (key or "").strip()
    if not k:
        return ""
    if len(k) <= 10:
        return "***"
    return f"{k[:6]}...{k[-4:]}"


def _is_path_blocked(path: str) -> bool:
    p = os.path.realpath(path) if os.path.exists(path) else os.path.abspath(path)
    return any(p.startswith(bp) or bp in path for bp in BLOCKED_PATH_PATTERNS)


def _auto_git_snapshot(path: str, action: str):
    """Auto-commits edits under /opt/ufi-automations so the user can always rollback cleanly."""
    try:
        abs_p = os.path.abspath(path)
        if not abs_p.startswith(AUTOMATIONS_DIR):
            return
        if not os.path.isdir(os.path.join(AUTOMATIONS_DIR, ".git")):
            subprocess.run(["git", "init", "-q"], cwd=AUTOMATIONS_DIR, timeout=8)
            subprocess.run(["git", "config", "user.name", "UFI-Agent"], cwd=AUTOMATIONS_DIR, timeout=5)
            subprocess.run(["git", "config", "user.email", "agent@ufi.local"], cwd=AUTOMATIONS_DIR, timeout=5)
        rel = os.path.relpath(abs_p, AUTOMATIONS_DIR)
        subprocess.run(["git", "add", rel], cwd=AUTOMATIONS_DIR, timeout=8, capture_output=True)
        subprocess.run(
            ["git", "commit", "-q", "-m", f"agent({action}): {rel}"],
            cwd=AUTOMATIONS_DIR,
            timeout=8,
            capture_output=True,
        )
    except Exception:
        pass


def _http_json_sync(
    url: str,
    api_key: str,
    payload: dict | None = None,
    proxy_url: str | None = None,
    timeout: int = 90,
) -> dict:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "User-Agent": "UFI-Agent/1.0",
    }
    data = None
    method = "GET"
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = "POST"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    ssl_ctx = ssl.create_default_context()
    handlers = [urllib.request.HTTPSHandler(context=ssl_ctx)]
    if proxy_url:
        handlers.insert(0, urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    opener = urllib.request.build_opener(*handlers)
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {e.code}: {err_body}") from e


def _is_china_direct_host(url: str) -> bool:
    u = (url or "").lower()
    return any(h in u for h in ("fastaitoken.com", "deepseek.com", "siliconflow.cn", "bigmodel.cn", "dashscope.aliyuncs.com", "volces.com"))


def _apply_reasoning_params(payload: dict, provider_type: str, base_url: str, model: str, effort: str):
    """Maps unified reasoning_effort ('off'|'low'|'medium'|'high') cleanly across DeepSeek & OpenAI relays."""
    eff = (effort or "off").strip().lower()
    if eff not in ("off", "low", "medium", "high"):
        eff = "off"
    m_low = (model or "").lower()
    is_deepseek = (provider_type == "deepseek") or ("deepseek" in (base_url or "").lower()) or m_low.startswith("deepseek")

    if is_deepseek:
        if eff == "off":
            if m_low in ("deepseek-flash", "deepseek-v4-pro"):
                payload["thinking"] = {"type": "disabled"}
        else:
            if m_low == "deepseek-chat":
                payload["model"] = "deepseek-reasoner"
            elif m_low == "deepseek-reasoner":
                pass
            else:
                payload["reasoning_effort"] = eff
    else:
        if eff != "off":
            payload["reasoning_effort"] = eff


class AgentController:
    def __init__(self, db, proxy_provider=None):
        self.db = db
        self.proxy_provider = proxy_provider
        self._busy = False
        self._seed_default_providers()

    def _seed_default_providers(self):
        with self.db.conn() as c:
            cnt = c.execute("SELECT COUNT(*) FROM ai_providers").fetchone()[0]
            if cnt == 0:
                now = time.time()
                c.execute(
                    """INSERT INTO ai_providers
                    (name, provider_type, base_url, api_key, default_model, models_json, supports_reasoning, enabled, created_at, updated_at)
                    VALUES(?,?,?,?,?,?,1,1,?,?)""",
                    (
                        "DeepSeek 官方",
                        "deepseek",
                        "https://api.deepseek.com",
                        "",
                        "deepseek-flash",
                        json.dumps(["deepseek-flash", "deepseek-v4-pro", "deepseek-chat", "deepseek-reasoner"]),
                        now,
                        now,
                    ),
                )
                c.execute(
                    """INSERT INTO ai_providers
                    (name, provider_type, base_url, api_key, default_model, models_json, supports_reasoning, enabled, created_at, updated_at)
                    VALUES(?,?,?,?,?,?,1,1,?,?)""",
                    (
                        "ChatGPT 中转站",
                        "openai",
                        "",
                        "",
                        "gpt-5.2",
                        json.dumps(["gpt-5.2", "gpt-5-mini", "gpt-4.1", "o4-mini", "o3"]),
                        now,
                        now,
                    ),
                )

    # -------- Provider Management --------
    def list_providers(self, include_secrets: bool = False) -> list[dict]:
        with self.db.conn() as c:
            rows = [dict(r) for r in c.execute("SELECT * FROM ai_providers ORDER BY id ASC").fetchall()]
        out = []
        for r in rows:
            try:
                r["models"] = json.loads(r.get("models_json") or "[]")
            except Exception:
                r["models"] = []
            r["has_key"] = bool((r.get("api_key") or "").strip())
            r["api_key_masked"] = _mask_key(r.get("api_key", ""))
            if not include_secrets:
                r["api_key"] = ""
            out.append(r)
        return out

    def get_provider(self, provider_id: int | None = None, include_secrets: bool = True) -> dict | None:
        provs = self.list_providers(include_secrets=include_secrets)
        if provider_id:
            for p in provs:
                if int(p["id"]) == int(provider_id):
                    return p
        # Prefer first enabled provider that has both base_url and api_key
        for p in provs:
            if p["enabled"] and p["has_key"] and (p.get("base_url") or "").strip():
                return p
        return provs[0] if provs else None

    def save_provider(self, data: dict) -> int:
        pid = data.get("id")
        name = str(data.get("name") or "").strip()
        if not name:
            raise ValueError("服务商名称不能为空")
        ptype = str(data.get("provider_type") or "openai").strip().lower()
        if ptype not in ("deepseek", "openai", "custom"):
            ptype = "openai"
        base_url = _normalize_base_url(str(data.get("base_url") or ""))
        api_key = str(data.get("api_key") or "").strip()
        default_model = str(data.get("default_model") or "").strip()
        models_raw = data.get("models")
        if isinstance(models_raw, str):
            models = [m.strip() for m in re.split(r"[,;\n]+", models_raw) if m.strip()]
        elif isinstance(models_raw, list):
            models = [str(m).strip() for m in models_raw if str(m).strip()]
        else:
            models = []
        if default_model and default_model not in models:
            models.insert(0, default_model)
        enabled = 1 if data.get("enabled", True) else 0
        supports_reasoning = 1 if data.get("supports_reasoning", True) else 0
        if "direct_only" in data:
            direct_only = 1 if data["direct_only"] else 0
        else:
            direct_only = 1 if _is_china_direct_host(base_url) else 0
        now = time.time()

        with self.db.conn() as c:
            if pid:
                existing = c.execute("SELECT api_key, models_json FROM ai_providers WHERE id=?", (int(pid),)).fetchone()
                if not existing:
                    raise ValueError("服务商不存在")
                if not api_key or api_key.startswith("***"):
                    api_key = existing["api_key"]
                if not models:
                    try:
                        models = json.loads(existing["models_json"] or "[]")
                    except Exception:
                        models = []
                c.execute(
                    """UPDATE ai_providers SET name=?, provider_type=?, base_url=?, api_key=?,
                    default_model=?, models_json=?, supports_reasoning=?, direct_only=?, enabled=?, updated_at=? WHERE id=?""",
                    (
                        name,
                        ptype,
                        base_url,
                        api_key,
                        default_model,
                        json.dumps(models, ensure_ascii=False),
                        supports_reasoning,
                        direct_only,
                        enabled,
                        now,
                        int(pid),
                    ),
                )
                return int(pid)
            else:
                cur = c.execute(
                    """INSERT INTO ai_providers
                    (name, provider_type, base_url, api_key, default_model, models_json, supports_reasoning, direct_only, enabled, created_at, updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        name,
                        ptype,
                        base_url,
                        api_key,
                        default_model,
                        json.dumps(models, ensure_ascii=False),
                        supports_reasoning,
                        direct_only,
                        enabled,
                        now,
                        now,
                    ),
                )
                return int(cur.lastrowid)

    def delete_provider(self, provider_id: int):
        with self.db.conn() as c:
            c.execute("DELETE FROM ai_providers WHERE id=?", (int(provider_id),))

    async def fetch_provider_models(self, provider_id: int) -> tuple[bool, list[str] | str]:
        prov = self.get_provider(provider_id, include_secrets=True)
        if not prov:
            return False, "服务商不存在"
        if not prov.get("base_url") or not prov.get("api_key"):
            return False, "请先填写 Base URL 与 API Key"
        url = _models_endpoint(prov["base_url"])
        direct_only = bool(prov.get("direct_only")) or _is_china_direct_host(prov["base_url"])
        try:
            data = await self._request_with_fallback(url, prov["api_key"], payload=None, timeout=20, direct_only=direct_only)
        except Exception as e:
            return False, f"拉取模型列表失败: {e}"
        items = data.get("data") or []
        raw_models = sorted({str(it.get("id", "")).strip() for it in items if isinstance(it, dict) and it.get("id")})
        # Put chat/reasoning models ahead of image-only models
        chat_models = [m for m in raw_models if "image" not in m.lower()]
        img_models = [m for m in raw_models if "image" in m.lower()]
        models = chat_models + img_models
        if prov.get("provider_type") == "deepseek":
            for alias in ("deepseek-chat", "deepseek-reasoner"):
                if alias not in models:
                    models.append(alias)
        if not models:
            return False, "接口返回空模型列表"
        with self.db.conn() as c:
            c.execute(
                "UPDATE ai_providers SET models_json=?, updated_at=? WHERE id=?",
                (json.dumps(models, ensure_ascii=False), time.time(), int(provider_id)),
            )
        return True, models

    async def _request_with_fallback(
        self,
        url: str,
        api_key: str,
        payload: dict | None,
        timeout: int = 90,
        direct_only: bool = False,
    ) -> dict:
        try:
            return await asyncio.to_thread(_http_json_sync, url, api_key, payload, None, timeout)
        except RuntimeError:
            # HTTP 4xx/5xx from reachable API -> do NOT proxy retry
            raise
        except Exception as direct_err:
            if direct_only or not self.proxy_provider:
                raise direct_err
            async with self.proxy_provider(max_nodes=4) as proxy_url:
                if not proxy_url:
                    raise direct_err
                return await asyncio.to_thread(_http_json_sync, url, api_key, payload, proxy_url, timeout)

    # -------- Shared Single-Shot LLM Call (Used by Agent & NewsBrief) --------
    async def call_llm(
        self,
        messages: list[dict],
        provider_id: int | None = None,
        model: str | None = None,
        reasoning_effort: str = "off",
        tools: list[dict] | None = None,
        max_tokens: int = 1600,
        temperature: float | None = None,
        timeout: int = 95,
    ) -> dict:
        prov = self.get_provider(provider_id, include_secrets=True)
        if not prov:
            raise RuntimeError("尚未配置可用的 AI 服务商")
        if not (prov.get("base_url") or "").strip():
            raise RuntimeError(f"服务商「{prov['name']}」尚未填写 Base URL，请先在服务商配置中补全")
        if not (prov.get("api_key") or "").strip():
            raise RuntimeError(f"服务商「{prov['name']}」尚未填写 API Key")

        chosen_model = (model or prov.get("default_model") or "").strip()
        if not chosen_model:
            models = prov.get("models") or []
            chosen_model = models[0] if models else "deepseek-flash"

        payload: dict = {
            "model": chosen_model,
            "messages": messages,
            "max_tokens": max_tokens,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        _apply_reasoning_params(payload, prov.get("provider_type", "openai"), prov["base_url"], chosen_model, reasoning_effort)
        # Reasoning models often forbid custom temperature; only attach when effort == off and temperature is set
        if temperature is not None and reasoning_effort == "off" and "reasoner" not in payload["model"].lower():
            payload["temperature"] = temperature

        url = _chat_endpoint(prov["base_url"])
        direct_only = bool(prov.get("direct_only")) or _is_china_direct_host(prov["base_url"])
        try:
            resp = await self._request_with_fallback(url, prov["api_key"], payload, timeout=timeout, direct_only=direct_only)
        except RuntimeError as e:
            err_s = str(e).lower()
            # Graceful fallback if relay/model doesn't accept reasoning_effort / thinking / temperature
            if "http 400" in err_s and any(
                k in err_s for k in ("reasoning_effort", "thinking", "temperature", "unsupported", "unknown")
            ):
                payload.pop("reasoning_effort", None)
                payload.pop("thinking", None)
                payload.pop("temperature", None)
                resp = await self._request_with_fallback(url, prov["api_key"], payload, timeout=timeout, direct_only=direct_only)
            else:
                raise

        choices = resp.get("choices") or []
        if not choices:
            raise RuntimeError(f"模型返回为空: {json.dumps(resp, ensure_ascii=False)[:300]}")
        msg = choices[0].get("message") or {}
        usage = resp.get("usage") or {}
        return {
            "provider_id": prov["id"],
            "provider_name": prov["name"],
            "model": resp.get("model") or payload["model"],
            "content": msg.get("content") or "",
            "reasoning": msg.get("reasoning_content") or "",
            "tool_calls": msg.get("tool_calls") or [],
            "tokens_in": int(usage.get("prompt_tokens") or 0),
            "tokens_out": int(usage.get("completion_tokens") or 0),
            "finish_reason": choices[0].get("finish_reason") or "",
        }

    # -------- Tool Execution --------
    async def _exec_tool(self, name: str, args: dict) -> str:
        try:
            if name == "run_shell":
                cmd = str(args.get("command") or "").strip()
                cwd = str(args.get("cwd") or AUTOMATIONS_DIR).strip() or AUTOMATIONS_DIR
                if not os.path.isdir(cwd):
                    cwd = "/root"
                timeout = max(5, min(45, int(args.get("timeout") or 25)))
                for pat in EXTRA_SHELL_DENY:
                    if pat.search(cmd):
                        return "BLOCKED: 危险命令已被安全策略拦截。"
                res = await exec_shell_command(cmd, cwd=cwd, timeout=timeout)
                out = (res.get("stdout") or "") + (("\n[stderr]\n" + res["stderr"]) if res.get("stderr") else "")
                out = out.strip()
                if len(out) > 4000:
                    out = out[:3600] + "\n... [output truncated]"
                return f"exit_code={res.get('exit_code')}\n{out}"

            if name == "read_file":
                path = str(args.get("path") or "").strip()
                if not path or _is_path_blocked(path):
                    return "BLOCKED: 路径无效或属于硬件受保护路径。"
                if not os.path.isfile(path):
                    return f"ERROR: 文件不存在: {path}"
                if os.path.getsize(path) > 512 * 1024:
                    return "ERROR: 文件超过 512KB，请用 run_shell 分段查看。"
                lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
                s = max(1, int(args.get("start_line") or 1))
                e = min(len(lines), max(s, int(args.get("end_line") or (s + 199))))
                body = "\n".join(f"{i}: {lines[i - 1]}" for i in range(s, e + 1))
                if len(body) > 6000:
                    body = body[:5800] + "\n... [truncated]"
                return f"File: {path} (lines {s}-{e} of {len(lines)})\n{body}"

            if name == "edit_file":
                path = str(args.get("path") or "").strip()
                old_text = str(args.get("old_text") or "")
                new_text = str(args.get("new_text") or "")
                if not path or _is_path_blocked(path):
                    return "BLOCKED: 路径受保护。"
                if not os.path.isfile(path):
                    return f"ERROR: 文件不存在: {path}"
                raw = Path(path).read_text(encoding="utf-8")
                cnt = raw.count(old_text)
                if cnt == 0:
                    return "ERROR: 未找到完全匹配的 old_text，请先 read_file 核对。"
                if cnt > 1:
                    return f"ERROR: old_text 匹配了 {cnt} 处，请提供更多上下文使其唯一。"
                updated = raw.replace(old_text, new_text, 1)
                if path.endswith(".json"):
                    json.loads(updated)  # validate JSON before writing!
                tmp = path + ".agent.tmp"
                Path(tmp).write_text(updated, encoding="utf-8")
                os.replace(tmp, path)
                await asyncio.to_thread(_auto_git_snapshot, path, "edit")
                return f"OK: 已精准更新 {path}（如为 /opt/ufi-automations 已自动 Git 快照）"

            if name == "write_file":
                path = str(args.get("path") or "").strip()
                content = str(args.get("content") or "")
                if not path or _is_path_blocked(path):
                    return "BLOCKED: 路径受保护。"
                if path.endswith(".json"):
                    json.loads(content)  # validate JSON before writing!
                os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
                tmp = path + ".agent.tmp"
                Path(tmp).write_text(content, encoding="utf-8")
                os.replace(tmp, path)
                await asyncio.to_thread(_auto_git_snapshot, path, "write")
                return f"OK: 已写入 {path} ({len(content)} chars)"

            if name == "list_dir":
                path = str(args.get("path") or AUTOMATIONS_DIR).strip() or AUTOMATIONS_DIR
                if _is_path_blocked(path) or not os.path.isdir(path):
                    return f"ERROR: 目录不可访问: {path}"
                entries = []
                for name_i in sorted(os.listdir(path))[:120]:
                    full = os.path.join(path, name_i)
                    kind = "DIR " if os.path.isdir(full) else "FILE"
                    sz = os.path.getsize(full) if os.path.isfile(full) else 0
                    entries.append(f"{kind} {sz:>8d}  {name_i}")
                return f"Dir: {path}\n" + "\n".join(entries)

            return f"ERROR: 未知工具 {name}"
        except Exception as e:
            return f"ERROR: {e}"

    # -------- Session & Agentic Chat Loop --------
    def get_history(self, session_id: str = "default", limit: int = 40) -> list[dict]:
        with self.db.conn() as c:
            rows = c.execute(
                """SELECT id, role, content, reasoning, tool_calls_json, model, tokens_in, tokens_out, created_at
                FROM agent_messages WHERE session_id=? ORDER BY id DESC LIMIT ?""",
                (session_id, limit),
            ).fetchall()
        out = []
        for r in reversed(rows):
            d = dict(r)
            try:
                d["tool_calls"] = json.loads(d["tool_calls_json"]) if d["tool_calls_json"] else []
            except Exception:
                d["tool_calls"] = []
            out.append(d)
        return out

    def reset_session(self, session_id: str = "default"):
        with self.db.conn() as c:
            c.execute("DELETE FROM agent_messages WHERE session_id=?", (session_id,))

    def get_status(self, session_id: str = "default") -> dict:
        provs = self.list_providers(include_secrets=False)
        active_pid = int(self.db.get_setting("agent_provider_id", 0) or 0)
        if not active_pid and provs:
            for p in provs:
                if p["has_key"] and p.get("base_url"):
                    active_pid = p["id"]
                    break
            if not active_pid:
                active_pid = provs[0]["id"]
        git_log = []
        try:
            r = subprocess.run(
                ["git", "log", "-n", "6", "--pretty=format:%h|%ad|%s", "--date=short"],
                cwd=AUTOMATIONS_DIR,
                capture_output=True,
                text=True,
                timeout=4,
            )
            if r.returncode == 0 and r.stdout.strip():
                for line in r.stdout.strip().splitlines():
                    parts = line.split("|", 2)
                    if len(parts) == 3:
                        git_log.append({"hash": parts[0], "date": parts[1], "msg": parts[2]})
        except Exception:
            pass
        return {
            "busy": self._busy,
            "providers": provs,
            "config": {
                "provider_id": active_pid,
                "model": self.db.get_setting("agent_model", "deepseek-flash") or "deepseek-flash",
                "reasoning_effort": self.db.get_setting("agent_reasoning_effort", "off") or "off",
            },
            "messages": self.get_history(session_id=session_id, limit=40),
            "git_snapshots": git_log,
        }

    def save_agent_prefs(self, data: dict):
        updates = {}
        if "provider_id" in data:
            updates["agent_provider_id"] = int(data["provider_id"] or 0)
        if "model" in data:
            updates["agent_model"] = str(data["model"] or "").strip()
        if "reasoning_effort" in data:
            eff = str(data["reasoning_effort"] or "off").strip().lower()
            if eff in ("off", "low", "medium", "high"):
                updates["agent_reasoning_effort"] = eff
        if updates:
            self.db.set_settings(updates)

    async def compact_session(
        self,
        session_id: str = "default",
        provider_id: int | None = None,
        model: str | None = None,
    ) -> dict:
        hist = self.get_history(session_id=session_id, limit=60)
        if len(hist) < 3:
            return {"ok": True, "message": "当前对话较短，无需压缩", "count": len(hist)}
        transcript = []
        for m in hist:
            role = m["role"]
            txt = (m.get("content") or "").strip()
            if txt:
                transcript.append(f"[{role}] {txt[:800]}")
        prompt_msgs = [
            {
                "role": "system",
                "content": "你是上下文压缩器。请将以下运维对话压缩为一份精简中文要点（<=350字），保留：已修改的文件路径、关键配置变更、待办事项和重要报错。",
            },
            {"role": "user", "content": "\n".join(transcript)[-6000:]},
        ]
        pid = provider_id or int(self.db.get_setting("agent_provider_id", 0) or 0) or None
        use_model = model or self.db.get_setting("agent_model", "deepseek-chat") or "deepseek-chat"
        res = await self.call_llm(
            prompt_msgs,
            provider_id=pid,
            model=use_model,
            reasoning_effort="off",
            max_tokens=600,
            temperature=0.2,
        )
        summary = (res.get("content") or "").strip()
        now = time.time()
        with self.db.conn() as c:
            c.execute("DELETE FROM agent_messages WHERE session_id=?", (session_id,))
            c.execute(
                """INSERT INTO agent_messages(session_id, role, content, model, tokens_in, tokens_out, created_at)
                VALUES(?, 'assistant', ?, ?, ?, ?, ?)""",
                (
                    session_id,
                    f"【已压缩历史上下文】\n{summary}",
                    res.get("model", ""),
                    res.get("tokens_in", 0),
                    res.get("tokens_out", 0),
                    now,
                ),
            )
        return {"ok": True, "message": "上下文已压缩", "summary": summary}

    async def rollback_last_snapshot(self) -> tuple[bool, str]:
        try:
            r = await asyncio.to_thread(
                subprocess.run,
                ["git", "revert", "--no-edit", "HEAD"],
                cwd=AUTOMATIONS_DIR,
                capture_output=True,
                text=True,
                timeout=10,
            )
            if r.returncode == 0:
                return True, "已回滚最近一次 /opt/ufi-automations 配置变更"
            return False, (r.stderr or r.stdout or "回滚失败").strip()[:200]
        except Exception as e:
            return False, str(e)

    async def chat(
        self,
        user_text: str,
        session_id: str = "default",
        provider_id: int | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        max_steps: int = 8,
    ) -> dict:
        prompt = (user_text or "").strip()
        if not prompt:
            raise ValueError("输入不能为空")
        if self._busy:
            raise RuntimeError("AI Agent 正在执行上一条任务，请稍候")

        # Built-in slash shortcuts just like Codex CLI
        if prompt == "/reset" or prompt == "/clear":
            self.reset_session(session_id)
            return {"ok": True, "reply": "已清空当前对话历史。", "steps": [], "tokens_in": 0, "tokens_out": 0}
        if prompt == "/compact":
            res = await self.compact_session(session_id, provider_id=provider_id, model=model)
            return {"ok": True, "reply": res.get("summary") or res.get("message", "已压缩"), "steps": [], "tokens_in": 0, "tokens_out": 0}

        pid = provider_id if provider_id is not None else (int(self.db.get_setting("agent_provider_id", 0) or 0) or None)
        use_model = (model or self.db.get_setting("agent_model", "deepseek-flash") or "deepseek-flash").strip()
        use_effort = (reasoning_effort or self.db.get_setting("agent_reasoning_effort", "off") or "off").strip().lower()

        self._busy = True
        t0 = time.monotonic()
        total_in = 0
        total_out = 0
        step_trace = []
        used_model = use_model
        final_reply = ""
        final_reasoning = ""

        try:
            # Build conversation messages from recent history (last 14 user/assistant messages)
            hist = self.get_history(session_id=session_id, limit=14)
            msgs: list[dict] = [{"role": "system", "content": AGENT_SYSTEM_PROMPT}]
            for h in hist:
                if h["role"] in ("user", "assistant") and (h.get("content") or "").strip():
                    msgs.append({"role": h["role"], "content": h["content"][:3000]})
            msgs.append({"role": "user", "content": prompt})

            # Save user message immediately
            now = time.time()
            with self.db.conn() as c:
                c.execute(
                    "INSERT INTO agent_messages(session_id, role, content, created_at) VALUES(?, 'user', ?, ?)",
                    (session_id, prompt, now),
                )

            for step_i in range(1, max_steps + 1):
                res = await self.call_llm(
                    msgs,
                    provider_id=pid,
                    model=use_model,
                    reasoning_effort=use_effort,
                    tools=AGENT_TOOLS,
                    max_tokens=2048,
                    temperature=0.2,
                )
                used_model = res.get("model") or use_model
                total_in += res.get("tokens_in", 0)
                total_out += res.get("tokens_out", 0)
                tcalls = res.get("tool_calls") or []
                content = (res.get("content") or "").strip()
                reasoning = (res.get("reasoning") or "").strip()
                if reasoning:
                    final_reasoning = reasoning

                if not tcalls:
                    final_reply = content or "（任务已完成）"
                    break

                # Preserve reasoning_content in in-turn assistant message (required by DeepSeek thinking+tools!)
                asst_msg: dict = {"role": "assistant", "content": content or "", "tool_calls": tcalls}
                if reasoning:
                    asst_msg["reasoning_content"] = reasoning
                msgs.append(asst_msg)

                for tc in tcalls:
                    tc_id = tc.get("id") or f"call_{step_i}"
                    fn = tc.get("function") or {}
                    fn_name = fn.get("name") or ""
                    raw_args = fn.get("arguments") or "{}"
                    try:
                        parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                    except Exception:
                        parsed_args = {}
                    tool_out = await self._exec_tool(fn_name, parsed_args)
                    step_trace.append(
                        {
                            "step": step_i,
                            "tool": fn_name,
                            "args": parsed_args,
                            "result": tool_out[:1200],
                        }
                    )
                    msgs.append({"role": "tool", "tool_call_id": tc_id, "content": tool_out})
            else:
                final_reply = final_reply or "已达到单轮最大工具调用步数，请继续补充指令。"

            with self.db.conn() as c:
                c.execute(
                    """INSERT INTO agent_messages
                    (session_id, role, content, reasoning, tool_calls_json, model, tokens_in, tokens_out, created_at)
                    VALUES(?, 'assistant', ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        session_id,
                        final_reply,
                        final_reasoning[:3000],
                        json.dumps(step_trace, ensure_ascii=False),
                        used_model,
                        total_in,
                        total_out,
                        time.time(),
                    ),
                )

            return {
                "ok": True,
                "reply": final_reply,
                "reasoning": final_reasoning[:3000],
                "steps": step_trace,
                "model": used_model,
                "effort": use_effort,
                "tokens_in": total_in,
                "tokens_out": total_out,
                "duration_sec": round(time.monotonic() - t0, 1),
            }
        finally:
            self._busy = False
