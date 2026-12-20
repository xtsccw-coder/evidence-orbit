#!/usr/bin/env python3
"""Universal Zero-Dependency Multi-Provider LLM Client & Local Config Manager.

Pure Python 3.10+ standard library only (zero third-party pip packages).
Supports:
  - OpenAI-compatible Chat Completions (DeepSeek, Qwen, GLM, Kimi, MiniMax,
    Doubao/Volcengine, SiliconFlow, OpenRouter, OpenAI, Ollama, LM Studio, Custom)
  - Anthropic Messages API (Claude official & compatible proxies)
  - Google Gemini REST API (generativelanguage.googleapis.com)

The command-line profile manager uses llm_config.local.json. The desktop app
passes a separate in-memory profile and handles optional Windows storage itself.
"""

from __future__ import annotations

import html
import ipaddress
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

CONFIG_FILENAME = "llm_config.local.json"
DEFAULT_TIMEOUT_SEC = 180
DEFAULT_TEMPERATURE = 0.7
DEFAULT_MAX_TOKENS = 4096
MAX_PROFILES = 30
MAX_RESPONSE_BYTES = 4 * 1024 * 1024

ALLOWED_API_TYPES = frozenset({"openai", "anthropic", "gemini"})
PROFILE_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")

PROVIDER_PRESETS: list[dict[str, Any]] = [
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "api_type": "openai",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "models_hint": ["deepseek-chat", "deepseek-reasoner"],
        "requires_key": True,
        "key_url": "https://platform.deepseek.com/api_keys",
        "note": "性价比高、中文网感与长文归纳能力强（推荐）",
    },
    {
        "id": "qwen",
        "name": "通义千问 Qwen",
        "api_type": "openai",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_model": "qwen-plus",
        "models_hint": ["qwen-plus", "qwen-max", "qwen-turbo", "qwen3-235b-a22b"],
        "requires_key": True,
        "key_url": "https://bailian.console.aliyun.com/",
        "note": "阿里云百炼 OpenAI 兼容接口，国内直连稳定",
    },
    {
        "id": "zhipu",
        "name": "智谱 GLM",
        "api_type": "openai",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "default_model": "glm-4-plus",
        "models_hint": ["glm-4-plus", "glm-4-flash", "glm-4.5"],
        "requires_key": True,
        "key_url": "https://open.bigmodel.cn/",
        "note": "国内直连，glm-4-flash 含免费额度",
    },
    {
        "id": "kimi",
        "name": "月之暗面 Kimi",
        "api_type": "openai",
        "base_url": "https://api.moonshot.cn/v1",
        "default_model": "moonshot-v1-8k",
        "models_hint": ["moonshot-v1-8k", "moonshot-v1-32k", "kimi-k2-0711-preview"],
        "requires_key": True,
        "key_url": "https://platform.moonshot.cn/",
        "note": "长文本总结与中文流畅度优秀",
    },
    {
        "id": "minimax",
        "name": "MiniMax",
        "api_type": "openai",
        "base_url": "https://api.minimaxi.com/v1",
        "default_model": "MiniMax-Text-01",
        "models_hint": ["MiniMax-Text-01", "MiniMax-M1"],
        "requires_key": True,
        "key_url": "https://platform.minimaxi.com/",
        "note": "支持超长上下文与中文创作",
    },
    {
        "id": "doubao",
        "name": "火山方舟 / 豆包",
        "api_type": "openai",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "default_model": "doubao-1-5-pro-32k-250115",
        "models_hint": ["doubao-1-5-pro-32k-250115"],
        "requires_key": True,
        "key_url": "https://console.volcengine.com/ark",
        "note": "模型栏填写模型 ID 或您的推理接入点 Endpoint ID",
    },
    {
        "id": "siliconflow",
        "name": "硅基流动 SiliconFlow",
        "api_type": "openai",
        "base_url": "https://api.siliconflow.cn/v1",
        "default_model": "deepseek-ai/DeepSeek-V3",
        "models_hint": ["deepseek-ai/DeepSeek-V3", "Qwen/Qwen2.5-72B-Instruct", "Qwen/Qwen2.5-7B-Instruct"],
        "requires_key": True,
        "key_url": "https://cloud.siliconflow.cn/",
        "note": "聚合多家国产开源模型，部分小模型提供免费额度",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "api_type": "openai",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "google/gemini-2.5-flash",
        "models_hint": ["google/gemini-2.5-flash", "deepseek/deepseek-chat-v3-0324", "anthropic/claude-sonnet-4"],
        "requires_key": True,
        "key_url": "https://openrouter.ai/keys",
        "note": "一个 Key 统一接入全球主流大模型",
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "api_type": "openai",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4.1-mini",
        "models_hint": ["gpt-4.1-mini", "gpt-4.1", "gpt-4o"],
        "requires_key": True,
        "key_url": "https://platform.openai.com/api-keys",
        "note": "官方 OpenAI API",
    },
    {
        "id": "gemini",
        "name": "Google Gemini",
        "api_type": "gemini",
        "base_url": "https://generativelanguage.googleapis.com",
        "default_model": "gemini-2.5-flash",
        "models_hint": ["gemini-2.5-flash", "gemini-2.5-pro"],
        "requires_key": True,
        "key_url": "https://aistudio.google.com/apikey",
        "note": "Google AI Studio 提供免费开发额度，结构化输出稳定",
    },
    {
        "id": "anthropic",
        "name": "Anthropic Claude",
        "api_type": "anthropic",
        "base_url": "https://api.anthropic.com",
        "default_model": "claude-sonnet-4-20250514",
        "models_hint": ["claude-sonnet-4-20250514", "claude-3-7-sonnet-latest"],
        "requires_key": True,
        "key_url": "https://console.anthropic.com/",
        "note": "官方 Anthropic Messages API（兼容中转可修改 Base URL）",
    },
    {
        "id": "ollama",
        "name": "本地 Ollama（免 Key）",
        "api_type": "openai",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_model": "qwen2.5:14b",
        "models_hint": ["qwen2.5:14b", "qwen3:8b", "deepseek-r1:14b"],
        "requires_key": False,
        "key_url": "https://ollama.com/",
        "note": "完全离线本地运行，LM Studio 可改为 http://127.0.0.1:1234/v1",
    },
    {
        "id": "custom",
        "name": "自定义 OpenAI 兼容",
        "api_type": "openai",
        "base_url": "",
        "default_model": "",
        "models_hint": [],
        "requires_key": True,
        "key_url": "",
        "note": "支持任意 OneAPI / NewAPI / 自建中转或 vLLM 接口",
    },
]

_PRESET_MAP = {p["id"]: p for p in PROVIDER_PRESETS}
_FORBIDDEN_METADATA_HOSTS = frozenset(
    {
        "169.254.169.254",
        "metadata.google.internal",
        "metadata.goog",
        "instance-data",
    }
)
_LINK_LOCAL_V4 = ipaddress.ip_network("169.254.0.0/16")
_LINK_LOCAL_V6 = ipaddress.ip_network("fe80::/10")


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


def mask_api_key(key: str) -> str:
    s = str(key or "").strip()
    if not s:
        return ""
    if s.lower().startswith("env:"):
        return s
    if len(s) <= 8:
        return "****"
    return f"{s[:4]}****{s[-4:]}"


def resolve_api_key(raw_key: str) -> str:
    s = str(raw_key or "").strip()
    if not s:
        return ""
    if s.lower().startswith("env:"):
        var_name = s[4:].strip()
        if not var_name:
            return ""
        return str(os.environ.get(var_name) or "").strip()
    return s


def validate_llm_base_url(raw_url: str) -> tuple[bool, str]:
    u = str(raw_url or "").strip().rstrip("/")
    if not u:
        return False, "Base URL 不能为空"
    if len(u) > 512 or any(ch in u for ch in ("\x00", "\r", "\n", "\t", " ")):
        return False, "Base URL 包含非法空白或控制字符"
    try:
        parsed = urllib.parse.urlsplit(u)
    except ValueError as exc:
        return False, f"Base URL 格式无效: {exc}"
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        return False, "Base URL 仅允许 http:// 或 https://"
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return False, "Base URL 不得包含用户名密码凭据"
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        return False, "Base URL 缺少主机名"
    if host in _FORBIDDEN_METADATA_HOSTS:
        return False, f"禁止访问云元数据地址: {host}"
    try:
        ip_obj = ipaddress.ip_address(host)
        if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _LINK_LOCAL_V4:
            return False, "禁止访问链路本地地址 (169.254.0.0/16)"
        if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj in _LINK_LOCAL_V6:
            return False, "禁止访问 IPv6 链路本地地址"
    except ValueError:
        pass
    try:
        _ = parsed.port
    except ValueError:
        return False, "Base URL 端口号无效"
    return True, u


def default_config() -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "active_profile_id": "",
        "profiles": [],
        "web_assist": {
            "fetch_article_snippets": True,
            "tavily_api_key": "",
        },
    }


def config_path(base_dir: Path) -> Path:
    return Path(base_dir).resolve() / CONFIG_FILENAME


def load_raw_config(base_dir: Path) -> dict[str, Any]:
    p = config_path(base_dir)
    if not p.is_file():
        return default_config()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return default_config()
    except Exception:
        return default_config()
    profiles = data.get("profiles")
    if not isinstance(profiles, list):
        profiles = []
    clean_profiles = [x for x in profiles if isinstance(x, dict) and str(x.get("id") or "").strip()]
    web_assist = data.get("web_assist") if isinstance(data.get("web_assist"), dict) else {}
    return {
        "schema_version": "1.0",
        "active_profile_id": str(data.get("active_profile_id") or "").strip(),
        "profiles": clean_profiles,
        "web_assist": {
            "fetch_article_snippets": bool(web_assist.get("fetch_article_snippets", True)),
            "tavily_api_key": str(web_assist.get("tavily_api_key") or "").strip(),
        },
    }


def _profile_is_usable(profile: dict[str, Any]) -> bool:
    base_url = str(profile.get("base_url") or "").strip()
    model = str(profile.get("model") or "").strip()
    if not base_url or not model:
        return False
    provider = str(profile.get("provider") or "custom").strip().lower()
    preset = _PRESET_MAP.get(provider)
    requires_key = bool(preset.get("requires_key", True)) if preset else True
    # Localhost endpoints (Ollama / LM Studio / vLLM) do not require an API key
    try:
        host = (urllib.parse.urlsplit(base_url).hostname or "").strip().lower()
    except ValueError:
        host = ""
    if host in ("127.0.0.1", "localhost", "::1"):
        requires_key = False
    if not requires_key:
        return True
    return bool(resolve_api_key(str(profile.get("api_key") or "")))


def get_public_config(base_dir: Path) -> dict[str, Any]:
    raw = load_raw_config(base_dir)
    public_profiles: list[dict[str, Any]] = []
    usable_count = 0
    for prof in raw["profiles"]:
        key = str(prof.get("api_key") or "").strip()
        usable = _profile_is_usable(prof)
        if usable:
            usable_count += 1
        public_profiles.append(
            {
                "id": str(prof.get("id") or ""),
                "name": str(prof.get("name") or prof.get("model") or prof.get("id") or ""),
                "provider": str(prof.get("provider") or "custom"),
                "api_type": str(prof.get("api_type") or "openai"),
                "base_url": str(prof.get("base_url") or ""),
                "model": str(prof.get("model") or ""),
                "has_api_key": bool(key),
                "api_key_masked": mask_api_key(key),
                "temperature": float(prof.get("temperature", DEFAULT_TEMPERATURE)),
                "max_tokens": int(prof.get("max_tokens", DEFAULT_MAX_TOKENS)),
                "timeout_sec": int(prof.get("timeout_sec", DEFAULT_TIMEOUT_SEC)),
                "usable": usable,
            }
        )
    wa = raw["web_assist"]
    tav_key = str(wa.get("tavily_api_key") or "").strip()
    return {
        "ok": True,
        "configured": usable_count > 0,
        "active_profile_id": raw["active_profile_id"],
        "profiles": public_profiles,
        "web_assist": {
            "fetch_article_snippets": bool(wa.get("fetch_article_snippets", True)),
            "has_tavily_key": bool(tav_key),
            "tavily_key_masked": mask_api_key(tav_key),
        },
        "presets": PROVIDER_PRESETS,
    }


def get_models_catalog(base_dir: Path) -> dict[str, Any]:
    raw = load_raw_config(base_dir)
    profiles = raw["profiles"]
    active_id = raw["active_profile_id"]
    models: list[dict[str, Any]] = []
    default_id = ""
    default_label = "未配置模型（点击右上角配置）"
    usable_any = False

    for prof in profiles:
        pid = str(prof.get("id") or "").strip()
        if not pid:
            continue
        provider_id = str(prof.get("provider") or "custom").strip().lower()
        preset = _PRESET_MAP.get(provider_id)
        group = preset["name"] if preset else "自定义模型"
        name = str(prof.get("name") or "").strip()
        model_id = str(prof.get("model") or "").strip()
        label = f"{name} · {model_id}" if (name and model_id and name != model_id) else (name or model_id or pid)
        usable = _profile_is_usable(prof)
        if usable:
            usable_any = True
        models.append(
            {
                "id": pid,
                "label": label,
                "group": group,
                "provider": provider_id,
                "model": model_id,
                "usable": usable,
                "has_tier": True,
            }
        )
        if pid == active_id:
            default_id = pid
            default_label = label

    if not default_id and models:
        first_usable = next((m for m in models if m["usable"]), models[0])
        default_id = first_usable["id"]
        default_label = first_usable["label"]

    return {
        "ok": True,
        "configured": usable_any,
        "default_id": default_id,
        "default_label": default_label,
        "models": models,
        "source": "local_config",
        "refreshed": False,
    }


def save_config(base_dir: Path, payload: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(payload, dict):
        return None, "请求体必须是 JSON 对象"
    existing = load_raw_config(base_dir)
    existing_map = {str(p.get("id") or ""): p for p in existing["profiles"]}

    raw_profiles = payload.get("profiles")
    if not isinstance(raw_profiles, list):
        return None, "Field 'profiles' must be an array"
    if len(raw_profiles) > MAX_PROFILES:
        return None, f"最多保存 {MAX_PROFILES} 个模型配置"

    cleaned_profiles: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for idx, item in enumerate(raw_profiles):
        if not isinstance(item, dict):
            return None, f"profiles[{idx}] 必须是对象"
        pid = str(item.get("id") or "").strip()
        if not pid or not PROFILE_ID_RE.match(pid):
            return None, f"profiles[{idx}].id 格式无效（仅允许字母数字 . _ : -）"
        if pid in seen_ids:
            return None, f"profiles[{idx}].id 重复: {pid}"
        seen_ids.add(pid)

        provider = str(item.get("provider") or "custom").strip().lower()
        api_type = str(item.get("api_type") or "openai").strip().lower()
        if api_type not in ALLOWED_API_TYPES:
            return None, f"profiles[{idx}].api_type 仅支持 {sorted(ALLOWED_API_TYPES)}"

        ok_url, clean_url_or_err = validate_llm_base_url(str(item.get("base_url") or ""))
        if not ok_url:
            return None, f"配置「{item.get('name') or pid}」的 {clean_url_or_err}"

        model = str(item.get("model") or "").strip()
        if not model or len(model) > 120:
            return None, f"配置「{item.get('name') or pid}」的模型名称不能为空且不超过 120 字符"

        name = str(item.get("name") or "").strip()[:80] or model

        prev = existing_map.get(pid, {})
        prev_key = str(prev.get("api_key") or "").strip()
        incoming_key = str(item.get("api_key") or "").strip()
        clear_key = bool(item.get("clear_api_key", False))
        if clear_key:
            final_key = ""
        elif not incoming_key or (prev_key and incoming_key == mask_api_key(prev_key)):
            final_key = prev_key
        else:
            final_key = incoming_key

        try:
            temp = float(item.get("temperature", DEFAULT_TEMPERATURE))
        except (TypeError, ValueError):
            temp = DEFAULT_TEMPERATURE
        temp = max(0.0, min(2.0, temp))

        try:
            max_tokens = int(item.get("max_tokens", DEFAULT_MAX_TOKENS))
        except (TypeError, ValueError):
            max_tokens = DEFAULT_MAX_TOKENS
        max_tokens = max(256, min(32768, max_tokens))

        try:
            timeout_sec = int(item.get("timeout_sec", DEFAULT_TIMEOUT_SEC))
        except (TypeError, ValueError):
            timeout_sec = DEFAULT_TIMEOUT_SEC
        timeout_sec = max(15, min(600, timeout_sec))

        cleaned_profiles.append(
            {
                "id": pid,
                "name": name,
                "provider": provider,
                "api_type": api_type,
                "base_url": clean_url_or_err,
                "model": model,
                "api_key": final_key,
                "temperature": round(temp, 2),
                "max_tokens": max_tokens,
                "timeout_sec": timeout_sec,
            }
        )

    active_id = str(payload.get("active_profile_id") or "").strip()
    if active_id and active_id not in seen_ids:
        active_id = cleaned_profiles[0]["id"] if cleaned_profiles else ""
    if not active_id and cleaned_profiles:
        active_id = cleaned_profiles[0]["id"]

    raw_wa = payload.get("web_assist") if isinstance(payload.get("web_assist"), dict) else {}
    prev_tav = str(existing["web_assist"].get("tavily_api_key") or "").strip()
    in_tav = str(raw_wa.get("tavily_api_key") or "").strip()
    if bool(raw_wa.get("clear_tavily_key", False)):
        final_tav = ""
    elif not in_tav or (prev_tav and in_tav == mask_api_key(prev_tav)):
        final_tav = prev_tav
    else:
        final_tav = in_tav

    to_write = {
        "schema_version": "1.0",
        "active_profile_id": active_id,
        "profiles": cleaned_profiles,
        "web_assist": {
            "fetch_article_snippets": bool(raw_wa.get("fetch_article_snippets", existing["web_assist"].get("fetch_article_snippets", True))),
            "tavily_api_key": final_tav,
        },
    }
    _atomic_write_json(config_path(base_dir), to_write)
    return get_public_config(base_dir), None


def resolve_profile(base_dir: Path, profile_id: str = "") -> dict[str, Any]:
    raw = load_raw_config(base_dir)
    profiles = raw["profiles"]
    if not profiles:
        raise RuntimeError("尚未配置任何大模型 API，请先点击界面右上角「⚙️ 配置模型 API」填入任意模型（如 DeepSeek / 通义千问 / 智谱 / Gemini / 本地 Ollama）")

    wanted = str(profile_id or "").strip()
    chosen: dict[str, Any] | None = None
    if wanted:
        for p in profiles:
            if p["id"] == wanted or p["model"] == wanted:
                chosen = p
                break
    if chosen is None and raw["active_profile_id"]:
        for p in profiles:
            if p["id"] == raw["active_profile_id"]:
                chosen = p
                break
    if chosen is None:
        chosen = next((p for p in profiles if _profile_is_usable(p)), profiles[0])

    if not _profile_is_usable(chosen):
        raise RuntimeError(
            f"当前所选模型「{chosen.get('name') or chosen.get('model')}」尚未填写有效的 API Key，请点击「⚙️ 配置模型 API」补全后再试"
        )
    return dict(chosen)


def _read_bounded(resp: Any, limit: int = MAX_RESPONSE_BYTES) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = resp.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise RuntimeError(f"LLM API 响应体超过上限 ({limit} bytes)")
        chunks.append(chunk)
    return b"".join(chunks)


class NoModelRedirect(urllib.request.HTTPRedirectHandler):
    """Keep keys and prompts on the configured origin."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("模型接口返回重定向，请直接填写最终地址。")


def _post_json(url: str, headers: dict[str, str], body: dict[str, Any], timeout_sec: int) -> tuple[int, dict[str, Any] | str]:
    raw_body = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req_headers = {
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json",
        "User-Agent": "InfoStudio-Share/2.0",
    }
    req_headers.update(headers)
    req = urllib.request.Request(url, data=raw_body, headers=req_headers, method="POST")
    # Bypass system proxy strictly for localhost / 127.0.0.1 runtimes (Ollama / LM Studio)
    host = (urllib.parse.urlsplit(url).hostname or "").strip().lower()
    opener = (
        urllib.request.build_opener(NoModelRedirect(), urllib.request.ProxyHandler({}))
        if host in ("127.0.0.1", "localhost", "::1")
        else urllib.request.build_opener(NoModelRedirect())
    )
    try:
        with opener.open(req, timeout=timeout_sec) as resp:
            raw = _read_bounded(resp)
            text = raw.decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(text)
            except json.JSONDecodeError:
                return resp.status, text
    except urllib.error.HTTPError as exc:
        try:
            err_body = _read_bounded(exc, limit=65536).decode("utf-8", errors="replace")
        except Exception:
            err_body = ""
        try:
            exc.close()
        except Exception:
            pass
        detail = err_body[:400].strip()
        try:
            parsed_err = json.loads(err_body)
            if isinstance(parsed_err, dict):
                eobj = parsed_err.get("error")
                if isinstance(eobj, dict) and eobj.get("message"):
                    detail = str(eobj["message"])[:400]
                elif isinstance(eobj, str):
                    detail = eobj[:400]
                elif parsed_err.get("message"):
                    detail = str(parsed_err["message"])[:400]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {exc.code}: {detail or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"网络连接失败: {exc.reason}") from exc
    except TimeoutError as exc:
        raise RuntimeError(f"模型请求超时（>{timeout_sec}s），可尝试更换更快模型或在配置中调大超时秒数") from exc


def _call_openai_compat(
    profile: dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    *,
    expect_json: bool = False,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    base_url = str(profile["base_url"]).rstrip("/")
    if base_url.endswith("/chat/completions"):
        endpoint = base_url
    else:
        endpoint = f"{base_url}/chat/completions"

    api_key = resolve_api_key(str(profile.get("api_key") or ""))
    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if "openrouter.ai" in base_url.lower():
        headers["HTTP-Referer"] = "http://localhost"
        headers["X-Title"] = "Info Studio Share"

    model_name = str(profile["model"]).strip()
    temp = float(profile.get("temperature", DEFAULT_TEMPERATURE) if temperature is None else temperature)
    mtok = int(profile.get("max_tokens", DEFAULT_MAX_TOKENS) if max_tokens is None else max_tokens)
    timeout_sec = int(profile.get("timeout_sec", DEFAULT_TIMEOUT_SEC))

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    def _build_body(with_json_mode: bool) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model_name,
            "messages": messages,
            "max_tokens": mtok,
            "stream": False,
        }
        if "api.openai.com/" in base_url:
            payload["max_completion_tokens"] = payload.pop("max_tokens")
        if profile.get("provider") == "Magpie" or model_name.lower().startswith(("gpt-5", "gpt-6")):
            return payload
        # Reasoning models (e.g. o1/o3/deepseek-reasoner) often dislike temperature or response_format
        low_m = model_name.lower()
        if not (low_m.startswith("o1") or low_m.startswith("o3") or low_m.startswith("o4") or "reasoner" in low_m):
            payload["temperature"] = temp
            if with_json_mode:
                payload["response_format"] = {"type": "json_object"}
        return payload

    started = time.monotonic()
    try:
        _status, data = _post_json(endpoint, headers, _build_body(expect_json), timeout_sec)
    except RuntimeError as exc:
        if expect_json and "HTTP 400" in str(exc):
            # Fallback for OpenAI-compatible servers that do not support response_format
            _status, data = _post_json(endpoint, headers, _build_body(False), timeout_sec)
        else:
            raise
    elapsed_ms = int((time.monotonic() - started) * 1000)

    if not isinstance(data, dict):
        raise RuntimeError(f"模型返回非 JSON 对象响应: {str(data)[:200]}")
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise RuntimeError(f"模型响应缺少 choices 字段: {json.dumps(data, ensure_ascii=False)[:240]}")
    msg = choices[0].get("message") if isinstance(choices[0], dict) else {}
    content = ""
    if isinstance(msg, dict):
        raw_content = msg.get("content")
        if isinstance(raw_content, str):
            content = raw_content
        elif isinstance(raw_content, list):
            parts = [str(p.get("text") or "") for p in raw_content if isinstance(p, dict)]
            content = "\n".join(parts)
    if not content.strip():
        raise RuntimeError("模型返回空内容，请检查模型配额或切换模型重试")
    return {
        "text": content,
        "model": str(data.get("model") or model_name),
        "usage": data.get("usage") if isinstance(data.get("usage"), dict) else {},
        "elapsed_ms": elapsed_ms,
    }


def _call_anthropic(
    profile: dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    *,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    base_url = str(profile["base_url"]).rstrip("/")
    if base_url.endswith("/messages"):
        endpoint = base_url
    elif base_url.endswith("/v1"):
        endpoint = f"{base_url}/messages"
    else:
        endpoint = f"{base_url}/v1/messages"

    api_key = resolve_api_key(str(profile.get("api_key") or ""))
    if not api_key:
        raise RuntimeError("Anthropic 接口需要配置 API Key")
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
    }
    model_name = str(profile["model"]).strip()
    temp = float(profile.get("temperature", DEFAULT_TEMPERATURE) if temperature is None else temperature)
    mtok = int(profile.get("max_tokens", DEFAULT_MAX_TOKENS) if max_tokens is None else max_tokens)
    timeout_sec = int(profile.get("timeout_sec", DEFAULT_TIMEOUT_SEC))

    body = {
        "model": model_name,
        "max_tokens": mtok,
        "temperature": min(1.0, max(0.0, temp)),
        "system": system_prompt,
        "messages": [{"role": "user", "content": user_prompt}],
    }
    started = time.monotonic()
    _status, data = _post_json(endpoint, headers, body, timeout_sec)
    elapsed_ms = int((time.monotonic() - started) * 1000)

    if not isinstance(data, dict):
        raise RuntimeError(f"Anthropic 返回非 JSON 对象: {str(data)[:200]}")
    blocks = data.get("content")
    text_parts: list[str] = []
    if isinstance(blocks, list):
        for blk in blocks:
            if isinstance(blk, dict) and blk.get("type") == "text":
                text_parts.append(str(blk.get("text") or ""))
    content = "\n".join(text_parts).strip()
    if not content:
        raise RuntimeError("Anthropic 返回空内容")
    return {
        "text": content,
        "model": str(data.get("model") or model_name),
        "usage": data.get("usage") if isinstance(data.get("usage"), dict) else {},
        "elapsed_ms": elapsed_ms,
    }


def _call_gemini(
    profile: dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    *,
    expect_json: bool = False,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    base_url = str(profile["base_url"]).rstrip("/")
    model_name = str(profile["model"]).strip()
    clean_model = model_name[len("models/") :] if model_name.startswith("models/") else model_name
    if ":generateContent" in base_url:
        endpoint = base_url
    elif base_url.endswith("/v1beta") or base_url.endswith("/v1"):
        endpoint = f"{base_url}/models/{urllib.parse.quote(clean_model, safe='')}:generateContent"
    else:
        endpoint = f"{base_url}/v1beta/models/{urllib.parse.quote(clean_model, safe='')}:generateContent"

    api_key = resolve_api_key(str(profile.get("api_key") or ""))
    if not api_key:
        raise RuntimeError("Google Gemini 接口需要配置 API Key")
    headers = {"x-goog-api-key": api_key}
    temp = float(profile.get("temperature", DEFAULT_TEMPERATURE) if temperature is None else temperature)
    mtok = int(profile.get("max_tokens", DEFAULT_MAX_TOKENS) if max_tokens is None else max_tokens)
    timeout_sec = int(profile.get("timeout_sec", DEFAULT_TIMEOUT_SEC))

    gen_cfg: dict[str, Any] = {
        "temperature": temp,
        "maxOutputTokens": mtok,
    }
    if expect_json:
        gen_cfg["responseMimeType"] = "application/json"

    body: dict[str, Any] = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": gen_cfg,
    }
    started = time.monotonic()
    _status, data = _post_json(endpoint, headers, body, timeout_sec)
    elapsed_ms = int((time.monotonic() - started) * 1000)

    if not isinstance(data, dict):
        raise RuntimeError(f"Gemini 返回非 JSON 对象: {str(data)[:200]}")
    cands = data.get("candidates")
    if not isinstance(cands, list) or not cands:
        raise RuntimeError(f"Gemini 未返回候选内容: {json.dumps(data, ensure_ascii=False)[:240]}")
    parts = ((cands[0].get("content") or {}).get("parts") or []) if isinstance(cands[0], dict) else []
    text_parts = [str(p.get("text") or "") for p in parts if isinstance(p, dict) and p.get("text")]
    content = "\n".join(text_parts).strip()
    if not content:
        raise RuntimeError("Gemini 返回空内容（可能触发安全过滤）")
    return {
        "text": content,
        "model": clean_model,
        "usage": data.get("usageMetadata") if isinstance(data.get("usageMetadata"), dict) else {},
        "elapsed_ms": elapsed_ms,
    }


def call_llm_text(
    profile: dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    *,
    expect_json: bool = False,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    api_type = str(profile.get("api_type") or "openai").strip().lower()
    if api_type == "anthropic":
        return _call_anthropic(
            profile, system_prompt, user_prompt, temperature=temperature, max_tokens=max_tokens
        )
    if api_type == "gemini":
        return _call_gemini(
            profile,
            system_prompt,
            user_prompt,
            expect_json=expect_json,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    return _call_openai_compat(
        profile,
        system_prompt,
        user_prompt,
        expect_json=expect_json,
        temperature=temperature,
        max_tokens=max_tokens,
    )


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Robustly extract a JSON object from LLM text (strips <think> & markdown fences)."""
    cleaned = str(raw_text or "").strip()
    cleaned = re.sub(r"<think>.*?</think>", "", cleaned, flags=re.DOTALL | re.IGNORECASE).strip()
    # Strip fenced markdown blocks
    fence_m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fence_m:
        cleaned = fence_m.group(1).strip()

    def _try_parse(candidate: str) -> dict[str, Any] | None:
        try:
            obj = json.loads(candidate)
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            # Repair trailing commas before } or ]
            fixed = re.sub(r",\s*([}\]])", r"\1", candidate)
            try:
                obj = json.loads(fixed)
                return obj if isinstance(obj, dict) else None
            except json.JSONDecodeError:
                return None

    direct = _try_parse(cleaned)
    if direct is not None:
        return direct

    # Locate outermost balanced JSON object
    start = cleaned.find("{")
    if start == -1:
        raise ValueError("模型输出中未找到 JSON 对象（缺少 '{'）")
    depth = 0
    in_str = False
    escaped = False
    end = -1
    for i in range(start, len(cleaned)):
        ch = cleaned[i]
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = i
                break
    if end == -1:
        raise ValueError("模型输出的 JSON 对象不完整（可能被 max_tokens 截断）")
    parsed = _try_parse(cleaned[start : end + 1])
    if parsed is None:
        raise ValueError("无法解析模型输出的 JSON 内容")
    return parsed


def call_llm_json(
    profile: dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    *,
    required_keys: tuple[str, ...] = (),
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Call LLM expecting a JSON object, with 1 automatic JSON-repair retry on format errors."""
    res = call_llm_text(
        profile,
        system_prompt,
        user_prompt,
        expect_json=True,
        temperature=temperature,
        max_tokens=max_tokens,
    )
    try:
        parsed = extract_json_object(res["text"])
        missing = [k for k in required_keys if k not in parsed]
        if not missing:
            return parsed, res
        err_msg = f"缺少必填字段: {', '.join(missing)}"
    except Exception as exc:
        err_msg = str(exc)

    repair_prompt = (
        f"你上一轮的输出存在 JSON 格式或字段问题（{err_msg}）。\n"
        f"请仅输出一个严格合法的 UTF-8 JSON 对象（不要用 Markdown 代码块包裹，不要任何解释文字），"
        f"确保包含全部必填字段：{list(required_keys)}。\n\n"
        f"【上一轮原始输出片段】\n{res['text'][:6000]}"
    )
    res2 = call_llm_text(
        profile,
        "你是严格遵循 JSON Schema 的输出修复器，只返回合法 JSON 对象。",
        repair_prompt,
        expect_json=True,
        temperature=0.2,
        max_tokens=max_tokens,
    )
    parsed2 = extract_json_object(res2["text"])
    return parsed2, res2


def test_profile_connection(base_dir: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """Send a minimal ping request to test base_url + model + api_key connectivity."""
    pid = str(payload.get("id") or "").strip()
    existing = load_raw_config(base_dir)
    existing_map = {str(p.get("id") or ""): p for p in existing["profiles"]}
    prev = existing_map.get(pid, {})

    api_type = str(payload.get("api_type") or prev.get("api_type") or "openai").strip().lower()
    if api_type not in ALLOWED_API_TYPES:
        return {"ok": False, "error": f"不支持的协议类型: {api_type}"}
    ok_url, clean_url_or_err = validate_llm_base_url(str(payload.get("base_url") or prev.get("base_url") or ""))
    if not ok_url:
        return {"ok": False, "error": clean_url_or_err}
    model = str(payload.get("model") or prev.get("model") or "").strip()
    if not model:
        return {"ok": False, "error": "请填写模型名称（Model ID）"}

    prev_key = str(prev.get("api_key") or "").strip()
    in_key = str(payload.get("api_key") or "").strip()
    if not in_key or (prev_key and in_key == mask_api_key(prev_key)):
        use_key = prev_key
    else:
        use_key = in_key

    test_prof = {
        "id": pid or "test",
        "name": str(payload.get("name") or model),
        "provider": str(payload.get("provider") or "custom"),
        "api_type": api_type,
        "base_url": clean_url_or_err,
        "model": model,
        "api_key": use_key,
        "temperature": 0.1,
        "max_tokens": 32,
        "timeout_sec": 30,
    }
    if not _profile_is_usable(test_prof):
        return {"ok": False, "error": "该云端服务商需要填写 API Key"}

    try:
        res = call_llm_text(
            test_prof,
            "You are a concise connectivity probe.",
            "Reply with exactly: OK",
            expect_json=False,
            temperature=0.0,
            max_tokens=16,
        )
        return {
            "ok": True,
            "model": res.get("model") or model,
            "elapsed_ms": res.get("elapsed_ms", 0),
            "reply_preview": str(res.get("text") or "").strip()[:60],
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def discover_openai_models(base_dir: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """Query GET {base_url}/models for OpenAI-compatible endpoints."""
    pid = str(payload.get("id") or "").strip()
    existing = load_raw_config(base_dir)
    prev = next((p for p in existing["profiles"] if p["id"] == pid), {})
    ok_url, clean_url_or_err = validate_llm_base_url(str(payload.get("base_url") or prev.get("base_url") or ""))
    if not ok_url:
        return {"ok": False, "error": clean_url_or_err}
    base = clean_url_or_err.rstrip("/")
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    endpoint = f"{base}/models"

    prev_key = str(prev.get("api_key") or "").strip()
    in_key = str(payload.get("api_key") or "").strip()
    use_key = resolve_api_key(prev_key if (not in_key or (prev_key and in_key == mask_api_key(prev_key))) else in_key)
    headers: dict[str, str] = {"Accept": "application/json", "User-Agent": "InfoStudio-Share/2.0"}
    if use_key:
        headers["Authorization"] = f"Bearer {use_key}"

    host = (urllib.parse.urlsplit(endpoint).hostname or "").strip().lower()
    opener = (
        urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if host in ("127.0.0.1", "localhost", "::1")
        else urllib.request.build_opener()
    )
    req = urllib.request.Request(endpoint, headers=headers, method="GET")
    try:
        with opener.open(req, timeout=15) as resp:
            raw = _read_bounded(resp, limit=2 * 1024 * 1024)
        data = json.loads(raw.decode("utf-8", errors="replace"))
        rows = data.get("data") if isinstance(data, dict) and isinstance(data.get("data"), list) else []
        ids = sorted({str(r.get("id") or "").strip() for r in rows if isinstance(r, dict) and str(r.get("id") or "").strip()})
        return {"ok": True, "models": ids[:120], "total": len(ids)}
    except Exception as exc:
        return {"ok": False, "error": f"拉取模型列表失败: {exc}"}


def fetch_public_article_excerpt(url: str, *, max_chars: int = 1400, timeout: int = 10) -> str:
    """Safely fetch a compact plain-text excerpt from a public http(s) URL via DNS-pinned guard."""
    clean_u = str(url or "").strip()
    if not clean_u:
        return ""
    try:
        import tabloid_ops  # type: ignore[import-not-found]
    except Exception:
        return ""
    try:
        raw, _final_url = tabloid_ops._http_get_bytes_with_url(
            clean_u,
            timeout=timeout,
            accept="text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5",
        )
    except Exception:
        return ""
    text = raw.decode("utf-8", errors="replace")
    # Remove scripts, styles, nav, header, footer blocks
    text = re.sub(r"<(script|style|noscript|svg|nav|footer|header)\b[^>]*>.*?</\1>", " ", text, flags=re.DOTALL | re.IGNORECASE)
    # Extract paragraph/heading/article text cleanly
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "…"
    return text


def tavily_search(query: str, api_key: str, *, max_results: int = 5) -> list[dict[str, str]]:
    """Optional web search enrichment when the user provides a Tavily API key."""
    key = resolve_api_key(api_key)
    q = str(query or "").strip()
    if not key or not q:
        return []
    try:
        _st, data = _post_json(
            "https://api.tavily.com/search",
            {},
            {
                "api_key": key,
                "query": q[:300],
                "search_depth": "basic",
                "max_results": max(1, min(8, max_results)),
            },
            timeout_sec=18,
        )
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            return []
        out: list[dict[str, str]] = []
        for r in data["results"]:
            if not isinstance(r, dict):
                continue
            u = str(r.get("url") or "").strip()
            t = str(r.get("title") or "").strip()
            c = str(r.get("content") or "").strip()[:500]
            if u and t:
                out.append({"title": t, "url": u, "snippet": c})
        return out
    except Exception:
        return []
