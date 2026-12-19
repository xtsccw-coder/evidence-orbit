#!/usr/bin/env python3
"""Tabloid Studio (爆款工坊) zero-dependency operational engine & CLI.

Pure Python 3.12 standard library only (zero third-party dependencies).
Strictly isolated inside `tabloid/` — never reads or modifies serious radar
data (`data/`, `checkpoints/`, `site/`).
Timezone: Asia/Shanghai (UTC+8). Atomic LF UTF-8 writes.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import html
import http.client
import ipaddress
import json
import math
import os
import re
import secrets
import socket
import ssl
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

CST = timezone(timedelta(hours=8))

REPO_ROOT = Path(__file__).resolve().parent
TABLOID_DIR = REPO_ROOT / "tabloid"
SOURCES_JSON = TABLOID_DIR / "sources.json"
TEMPLATES_DIR = TABLOID_DIR / "templates"
PROMPTS_DIR = TABLOID_DIR / "prompts"
FEEDS_DIR = TABLOID_DIR / "feeds"
DRAFTS_DIR = TABLOID_DIR / "drafts"
EXPORTS_DIR = TABLOID_DIR / "exports"
WRITER_PROMPT_FILE = PROMPTS_DIR / "tabloid_writer.md"

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) GlobalInfoRadar/1.0"
DEFAULT_ACCEPT = "application/rss+xml, application/atom+xml, application/json, */*"
FETCH_TIMEOUT_SECONDS = 15
FETCH_MAX_WORKERS = 8
MAX_ITEMS_PER_SOURCE = 20
HN_MAX_ITEMS_PER_SOURCE = 12
SUMMARY_MAX_CHARS = 280
DEFAULT_ACCENT_COLOR = "#0f766e"
MAX_RESPONSE_BYTES = 5 * 1024 * 1024
MAX_REDIRECT_HOPS = 5

ALLOWED_MODES_LIST: tuple[str, ...] = (
    "rss",
    "hn_api",
    "v2ex_api",
    "lobsters_api",
    "github_trending",
    "agy_search",
)
ALLOWED_MODES = frozenset(ALLOWED_MODES_LIST)
ALLOWED_PLATFORMS = frozenset({"wechat", "toutiao", "share_html"})
ALLOWED_EXPORT_FORMATS = frozenset({"wechat_html", "toutiao_txt", "share_html"})

FIXED_API_ALLOWED_HOSTS: dict[str, frozenset[str]] = {
    "hn_api": frozenset({"hacker-news.firebaseio.com"}),
    "v2ex_api": frozenset({"www.v2ex.com", "v2ex.com"}),
    "lobsters_api": frozenset({"lobste.rs"}),
    "github_trending": frozenset({"github.com"}),
}

DEFAULT_BANNED_AI_WORDS: tuple[str, ...] = (
    "综上所述",
    "值得注意的是",
    "双刃剑",
    "拭目以待",
    "赋能",
    "毫无疑问",
    "不言而喻",
    "由此可见",
    "总而言之",
    "不仅如此",
    "不可否认",
    "归根结底",
)

VALID_ID_RE = re.compile(r"^[a-z0-9_-]{1,64}$")
VALID_DRAFT_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,80}$")
HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
HUMAN_SLOT_RE = re.compile(r"【\s*✍\ufe0f?\s*人工观点位")
_DNS_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")

_TUN_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")
_FORBIDDEN_HOST_EXACT = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "0.0.0.0",
        "::1",
        "::",
        "metadata.google.internal",
        "metadata.goog",
        "instance-data",
        "localtest.me",
        "lvh.me",
        "vcap.me",
    }
)
_FORBIDDEN_HOST_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".localdomain",
    ".lan",
    ".home",
    ".home.arpa",
    ".arpa",
    ".localtest.me",
    ".lvh.me",
    ".nip.io",
    ".sslip.io",
    ".xip.io",
    ".vcap.me",
)

_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_STYLE_BLOCK_RE = re.compile(r"<(?:script|style)\b[^>]*>.*?</(?:script|style)>", re.IGNORECASE | re.DOTALL)
_LOCAL_PATH_RE = re.compile(r"(?:(?<![A-Za-z0-9])[A-Za-z]:[\\/]|file:///)[^\s`'\"<>）)】]+")
_UNC_PATH_RE = re.compile(r"\\\\[A-Za-z0-9._-]+\\[^\s`'\"<>）)】]+")
_LOOPBACK_URL_RE = re.compile(
    r"https?://(?:127\.0\.0\.1|localhost|0\.0\.0\.0|\[::1\]|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|169\.254\.\d{1,3}\.\d{1,3})(?::\d+)?(?:/[^\s`'\"<>）)】]*)?",
    re.IGNORECASE,
)
_URL_CRED_RE = re.compile(r"https?://[^/\s@`'\"<>）)】]+@[^\s`'\"<>）)】]+", re.IGNORECASE)
_LOCAL_API_RE = re.compile(r"(?<![A-Za-z0-9])/(?:api/[a-zA-Z0-9_./-]+)")
_TRACKING_PARAMS = frozenset({
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "ref",
    "ref_src",
    "fbclid",
    "gclid",
})

COMPLIANCE_DISCLAIMER = "声明：本文基于公开信息源整理与个人视角点评，仅供信息参考与讨论交流，不构成任何投资、医疗或法律建议。"


class ComplianceBlockedError(ValueError):
    """Raised when a draft fails mandatory compliance checks (status == BLOCKED)."""

    def __init__(self, message: str, compliance: dict[str, Any]) -> None:
        super().__init__(message)
        self.compliance = compliance


class PathContainmentError(ValueError):
    """Raised when a path escapes its confined tabloid directory or traverses a symlink/reparse point."""


def _ensure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def now_cst() -> datetime:
    return datetime.now(CST)


def fmt_cst(dt: datetime | None = None) -> str:
    target = dt if dt is not None else now_cst()
    return target.astimezone(CST).replace(microsecond=0).isoformat()


def mtime_cst_iso(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=CST).replace(microsecond=0).isoformat()


def is_symlink_or_reparse(path: Path) -> bool:
    """Return True if path is a symlink or Windows reparse point (junction/mount)."""
    try:
        if path.is_symlink():
            return True
        st = os.lstat(path)
        if os.name == "nt":
            attrs = getattr(st, "st_file_attributes", 0)
            reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
            if attrs & reparse_flag:
                return True
        return stat.S_ISLNK(st.st_mode)
    except FileNotFoundError:
        return False
    except OSError:
        return True


def ensure_path_contained(base_dir: Path, target: Path, *, allow_base: bool = False) -> Path:
    """Ensure target resolves strictly inside base_dir with zero symlinks or reparse points."""
    if is_symlink_or_reparse(base_dir):
        raise PathContainmentError(f"Base directory is a symlink/reparse point: {base_dir}")
    base_resolved = base_dir.resolve()
    raw_target = target if target.is_absolute() else (base_resolved / target)
    norm_target = Path(os.path.normpath(str(raw_target)))
    try:
        rel = norm_target.relative_to(base_resolved)
    except ValueError as exc:
        raise PathContainmentError(f"Path escapes {base_dir.name}/ boundary: {target}") from exc

    cur = base_resolved
    for part in rel.parts:
        if part in ("", ".", ".."):
            raise PathContainmentError(f"Invalid path segment {part!r} in {target}")
        cur = cur / part
        if (cur.exists() or cur.is_symlink()) and is_symlink_or_reparse(cur):
            raise PathContainmentError(f"Symlink/reparse point rejected: {cur}")

    resolved = cur.resolve()
    if not resolved.is_relative_to(base_resolved):
        raise PathContainmentError(f"Resolved path escapes {base_dir.name}/ boundary: {target}")
    if not allow_base and resolved == base_resolved:
        raise PathContainmentError(f"Path must refer to a file inside {base_dir.name}/: {target}")
    return resolved


def write_text_atomic(path: Path, text: str) -> None:
    if (path.parent.exists() or path.parent.is_symlink()) and is_symlink_or_reparse(path.parent):
        raise PathContainmentError(f"Refusing to write inside symlink/reparse directory: {path.parent}")
    if (path.exists() or path.is_symlink()) and is_symlink_or_reparse(path):
        raise PathContainmentError(f"Refusing to overwrite symlink/reparse point: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    try:
        with tmp_path.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(normalized)
        os.replace(tmp_path, path)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def write_json_atomic(path: Path, data: Any) -> None:
    rendered = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    write_text_atomic(path, rendered)


def read_json_file_strict(path: Path) -> Any:
    """Read and parse JSON strictly (strips UTF-8 BOM; rejects symlinks/reparse points)."""
    if is_symlink_or_reparse(path):
        raise PathContainmentError(f"Refusing to read symlink/reparse point: {path}")
    if not path.is_file():
        raise FileNotFoundError(f"JSON file not found: {path}")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_json_file(path: Path, default: Any = None) -> Any:
    if is_symlink_or_reparse(path) or not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return default


def is_valid_id(value: Any) -> bool:
    return isinstance(value, str) and bool(VALID_ID_RE.match(value))


def is_valid_draft_id(value: Any) -> bool:
    return isinstance(value, str) and bool(VALID_DRAFT_ID_RE.match(value))


def _is_strictly_public_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    return bool(
        ip_obj.is_global
        and not (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        )
    )


def resolve_validated_public_http_url(
    url: Any,
    *,
    resolve_dns: bool = True,
    allowed_hosts: set[str] | frozenset[str] | None = None,
) -> tuple[bool, str, str | None]:
    """Strictly validate that url is a public http/https URL (SSRF & credential guard) and return pinned IP."""
    if not isinstance(url, str):
        return False, "URL must be a string", None
    u = url.strip()
    if not u:
        return False, "URL must not be empty", None
    if any(ch in u for ch in ("\x00", "\r", "\n", "\t", " ")):
        return False, "URL contains illegal whitespace or control characters", None

    try:
        parsed = urllib.parse.urlsplit(u)
    except ValueError as exc:
        return False, f"Malformed URL: {exc}", None

    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        return False, f"Unsupported URL scheme: {scheme!r}", None

    if not parsed.netloc:
        return False, "URL missing network location", None

    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return False, "URL must not contain username or password credentials", None

    try:
        port = parsed.port
    except ValueError:
        return False, "URL contains an invalid port", None
    if port not in (None, 80, 443):
        return False, f"URL port {port} is not allowed (only default 80/443 permitted)", None

    raw_host = parsed.hostname
    if not raw_host:
        return False, "URL missing hostname", None
    host = raw_host.strip().lower().rstrip(".")
    if not host:
        return False, "URL hostname is empty", None

    if host in _FORBIDDEN_HOST_EXACT or any(host.endswith(suf) for suf in _FORBIDDEN_HOST_SUFFIXES):
        return False, f"Forbidden internal/loopback hostname: {host!r}", None

    if allowed_hosts is not None:
        allowed_norm = {h.strip().lower().rstrip(".") for h in allowed_hosts if h}
        if host not in allowed_norm:
            return False, f"Host {host!r} is not in allowed hosts {sorted(allowed_norm)}", None

    is_literal_ip = False
    try:
        lit_ip = ipaddress.ip_address(host)
        is_literal_ip = True
    except ValueError:
        lit_ip = None

    if is_literal_ip and lit_ip is not None:
        if not _is_strictly_public_ip(lit_ip):
            return False, f"Non-public literal IP address rejected: {host}", None
        return True, "ok", str(lit_ip)

    # Must be a multi-label public DNS hostname (reject single-label & octal/hex/short IPv4 forms)
    if "." not in host:
        return False, f"Single-label hostname rejected: {host!r}", None
    labels = host.split(".")
    if any(not lbl or not _DNS_LABEL_RE.match(lbl) for lbl in labels):
        return False, f"Invalid DNS hostname syntax: {host!r}", None
    tld = labels[-1]
    if tld.isdigit() or tld.startswith("0x"):
        return False, f"Numeric/non-public TLD rejected: {host!r}", None

    pinned_ip: str | None = None
    if resolve_dns:
        target_port = port or (443 if scheme == "https" else 80)
        try:
            infos = socket.getaddrinfo(host, target_port, type=socket.SOCK_STREAM)
        except OSError as exc:
            return False, f"DNS resolution failed for {host!r}: {exc}", None
        if not infos:
            return False, f"DNS returned no addresses for {host!r}", None
        preferred_v4: str | None = None
        preferred_any: str | None = None
        for _af, _socktype, _proto, _canonname, sockaddr in infos:
            addr_raw = str(sockaddr[0]).split("%", 1)[0]
            try:
                resolved_ip = ipaddress.ip_address(addr_raw)
            except ValueError:
                return False, f"Invalid resolved IP address: {addr_raw!r}", None
            if isinstance(resolved_ip, ipaddress.IPv6Address) and resolved_ip.ipv4_mapped is not None:
                resolved_ip = resolved_ip.ipv4_mapped
            is_public = _is_strictly_public_ip(resolved_ip)
            is_tun = isinstance(resolved_ip, ipaddress.IPv4Address) and resolved_ip in _TUN_FAKE_IP_NET
            if not is_public and not is_tun:
                return False, f"Hostname {host!r} resolved to non-public IP {resolved_ip}", None
            ip_str = str(resolved_ip)
            if preferred_any is None:
                preferred_any = ip_str
            if isinstance(resolved_ip, ipaddress.IPv4Address) and preferred_v4 is None:
                preferred_v4 = ip_str
        pinned_ip = preferred_v4 or preferred_any

    return True, "ok", pinned_ip


def validate_public_http_url(
    url: Any,
    *,
    resolve_dns: bool = True,
    allowed_hosts: set[str] | frozenset[str] | None = None,
) -> tuple[bool, str]:
    """Strictly validate that url is a public http/https URL (SSRF & credential guard)."""
    ok, reason, _ = resolve_validated_public_http_url(
        url,
        resolve_dns=resolve_dns,
        allowed_hosts=allowed_hosts,
    )
    return ok, reason


def is_safe_http_url(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    u = url.strip()
    if not u or any(ch in u for ch in ("\x00", "\r", "\n")):
        return False
    try:
        parsed = urllib.parse.urlsplit(u)
    except ValueError:
        return False
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return False
    return True


def is_safe_public_url(url: Any) -> bool:
    ok, _ = validate_public_http_url(url, resolve_dns=False)
    return ok


def normalize_url(url: str) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw)
        scheme = parsed.scheme.lower()
        netloc = parsed.netloc.lower()
        if netloc.startswith("www."):
            netloc = netloc[4:]
        path = parsed.path.rstrip("/") or "/"
        query_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
        filtered = [(k, v) for k, v in query_pairs if k.lower() not in _TRACKING_PARAMS]
        query = urllib.parse.urlencode(filtered)
        return urllib.parse.urlunsplit((scheme, netloc, path, query, ""))
    except ValueError:
        return raw.rstrip("/")


def sanitize_accent_color(color: Any, default: str = DEFAULT_ACCENT_COLOR) -> str:
    if isinstance(color, str):
        c = color.strip()
        if HEX_COLOR_RE.match(c):
            return c
    return default


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    c = sanitize_accent_color(hex_color).lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) >= 6:
        try:
            return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
        except ValueError:
            pass
    return 15, 118, 110


def _tint_hex(hex_color: str, factor: float = 0.92) -> str:
    """Blend accent color toward white for crisp WeChat-safe inline hex backgrounds."""
    r, g, b = _hex_to_rgb(hex_color)
    tr = min(255, int(round(r + (255 - r) * factor)))
    tg = min(255, int(round(g + (255 - g) * factor)))
    tb = min(255, int(round(b + (255 - b) * factor)))
    return f"#{tr:02x}{tg:02x}{tb:02x}"


def _darken_hex(hex_color: str, factor: float = 0.25) -> str:
    r, g, b = _hex_to_rgb(hex_color)
    dr = max(0, int(round(r * (1.0 - factor))))
    dg = max(0, int(round(g * (1.0 - factor))))
    db = max(0, int(round(b * (1.0 - factor))))
    return f"#{dr:02x}{dg:02x}{db:02x}"


def _strip_html(raw: str, max_chars: int = SUMMARY_MAX_CHARS) -> str:
    if not raw:
        return ""
    cleaned = _SCRIPT_STYLE_BLOCK_RE.sub(" ", str(raw))
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if max_chars > 0 and len(cleaned) > max_chars:
        cleaned = cleaned[: max_chars - 1].rstrip() + "…"
    return cleaned


def _parse_any_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, (int, float)) and value > 0:
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc).astimezone(CST)
        except (OSError, OverflowError, ValueError):
            return None
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    # ISO-8601 attempt
    iso_candidate = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    try:
        dt = datetime.fromisoformat(iso_candidate)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(CST)
    except ValueError:
        pass
    # RFC-2822 / RSS pubDate attempt
    try:
        dt = parsedate_to_datetime(raw)
        if dt is not None:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(CST)
    except (TypeError, ValueError):
        pass
    return None


def _local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1].lower()
    if ":" in tag:
        return tag.rsplit(":", 1)[1].lower()
    return tag.lower()


def _safe_int(val: Any, default: int | None = 0, *, min_value: int | None = 0) -> int | None:
    if val is None or isinstance(val, bool):
        return default
    try:
        if isinstance(val, int):
            parsed = val
        elif isinstance(val, float):
            if not math.isfinite(val):
                return default
            parsed = int(val)
        elif isinstance(val, str):
            s = val.strip().replace(",", "")
            if not s:
                return default
            parsed = int(float(s))
        else:
            return default
    except (TypeError, ValueError, OverflowError):
        return default
    if min_value is not None and parsed < min_value:
        return min_value
    return parsed


def _clamp_future_dt(dt: datetime | None, now_dt: datetime | None = None) -> datetime | None:
    if dt is None:
        return None
    ref = now_dt if now_dt is not None else now_cst()
    return ref if dt > ref else dt


def _url_host_port_key(url: str) -> tuple[str, int]:
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    return host, port


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """Connect strictly to pre-validated IP to prevent DNS rebinding (TOCTOU)."""

    def __init__(
        self,
        host: str,
        port: int | None = None,
        *,
        pinned_ips: dict[tuple[str, int], str],
        **kwargs: Any,
    ) -> None:
        super().__init__(host, port=port, **kwargs)
        self._pinned_ips = pinned_ips

    def connect(self) -> None:
        if self._tunnel_host:
            super().connect()
            return
        key = (self.host.strip().lower().rstrip("."), int(self.port))
        pinned_ip = self._pinned_ips.get(key)
        if not pinned_ip:
            raise ValueError(f"Blocked unvalidated HTTP connection to {self.host}:{self.port}")
        self.sock = self._create_connection((pinned_ip, self.port), self.timeout, self.source_address)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Connect strictly to pre-validated IP while preserving TLS SNI & hostname check."""

    def __init__(
        self,
        host: str,
        port: int | None = None,
        *,
        pinned_ips: dict[tuple[str, int], str],
        **kwargs: Any,
    ) -> None:
        super().__init__(host, port=port, **kwargs)
        self._pinned_ips = pinned_ips

    def connect(self) -> None:
        if self._tunnel_host:
            super().connect()
            return
        key = (self.host.strip().lower().rstrip("."), int(self.port))
        pinned_ip = self._pinned_ips.get(key)
        if not pinned_ip:
            raise ValueError(f"Blocked unvalidated HTTPS connection to {self.host}:{self.port}")
        raw_sock = self._create_connection((pinned_ip, self.port), self.timeout, self.source_address)
        try:
            self.sock = self._context.wrap_socket(raw_sock, server_hostname=self.host)
        except Exception:
            raw_sock.close()
            raise


class _PinnedHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, pinned_ips: dict[tuple[str, int], str]) -> None:
        super().__init__()
        self._pinned_ips = pinned_ips

    def http_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(
            lambda host, **kw: _PinnedHTTPConnection(host, pinned_ips=self._pinned_ips, **kw),
            req,
        )


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(
        self,
        pinned_ips: dict[tuple[str, int], str],
        context: ssl.SSLContext | None = None,
    ) -> None:
        super().__init__(context=context or ssl.create_default_context())
        self._pinned_ips = pinned_ips

    def https_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(
            lambda host, **kw: _PinnedHTTPSConnection(host, pinned_ips=self._pinned_ips, **kw),
            req,
            context=self._context,
        )


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Validate every redirect hop against SSRF rules, pin hop IP, and cap total hops."""

    max_redirections = MAX_REDIRECT_HOPS

    def __init__(
        self,
        allowed_hosts: set[str] | frozenset[str] | None = None,
        pinned_ips: dict[tuple[str, int], str] | None = None,
    ) -> None:
        super().__init__()
        self.allowed_hosts = allowed_hosts
        self.pinned_ips = pinned_ips if pinned_ips is not None else {}

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        hops = int(getattr(req, "_safe_redirect_hops", 0)) + 1
        if hops > MAX_REDIRECT_HOPS:
            raise urllib.error.HTTPError(
                newurl,
                code,
                f"Too many redirects (exceeded {MAX_REDIRECT_HOPS} hops)",
                headers,
                fp,
            )
        ok, reason, hop_ip = resolve_validated_public_http_url(
            newurl,
            resolve_dns=True,
            allowed_hosts=self.allowed_hosts,
        )
        if not ok or not hop_ip:
            raise ValueError(f"Blocked unsafe redirect ({reason}): {newurl}")
        self.pinned_ips[_url_host_port_key(newurl)] = hop_ip
        next_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if next_req is not None:
            setattr(next_req, "_safe_redirect_hops", hops)
        return next_req


def _read_bounded_stream(resp: Any, limit: int = MAX_RESPONSE_BYTES) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = resp.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise ValueError(f"Response body exceeded maximum allowed size ({limit} bytes)")
        chunks.append(chunk)
    return b"".join(chunks)


def _decompress_bounded(raw: bytes, encoding: str, limit: int = MAX_RESPONSE_BYTES) -> bytes:
    if "gzip" in encoding:
        decomp = zlib.decompressobj(16 + zlib.MAX_WBITS)
        out = decomp.decompress(raw, limit + 1)
        if len(out) > limit or decomp.unconsumed_tail:
            raise ValueError(f"Decompressed gzip response exceeded maximum allowed size ({limit} bytes)")
        tail = decomp.flush()
        if len(out) + len(tail) > limit:
            raise ValueError(f"Decompressed gzip response exceeded maximum allowed size ({limit} bytes)")
        return out + tail
    if "deflate" in encoding:
        for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
            try:
                decomp = zlib.decompressobj(wbits)
                out = decomp.decompress(raw, limit + 1)
                if len(out) > limit or decomp.unconsumed_tail:
                    raise ValueError(f"Decompressed deflate response exceeded maximum allowed size ({limit} bytes)")
                tail = decomp.flush()
                if len(out) + len(tail) > limit:
                    raise ValueError(f"Decompressed deflate response exceeded maximum allowed size ({limit} bytes)")
                return out + tail
            except zlib.error:
                if wbits == -zlib.MAX_WBITS:
                    raise
    return raw


def _http_get_bytes_with_url(
    url: str,
    timeout: int = FETCH_TIMEOUT_SECONDS,
    accept: str = DEFAULT_ACCEPT,
    allowed_hosts: set[str] | frozenset[str] | None = None,
) -> tuple[bytes, str]:
    ok, reason, pinned_ip = resolve_validated_public_http_url(url, resolve_dns=True, allowed_hosts=allowed_hosts)
    if not ok or not pinned_ip:
        raise ValueError(f"Blocked unsafe URL ({reason}): {url}")

    pinned_ips: dict[tuple[str, int], str] = {_url_host_port_key(url): pinned_ip}
    handlers: list[Any] = [
        _PinnedHTTPHandler(pinned_ips),
        _PinnedHTTPSHandler(pinned_ips),
        _SafeRedirectHandler(allowed_hosts=allowed_hosts, pinned_ips=pinned_ips),
    ]
    if os.environ.get("RADAR_TRUST_SYSTEM_PROXY") != "1":
        handlers.insert(0, urllib.request.ProxyHandler({}))
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": accept,
            "Accept-Encoding": "gzip, deflate",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8,ja;q=0.7",
        },
        method="GET",
    )

    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            with opener.open(req, timeout=timeout) as resp:
                final_url = resp.geturl() or url
                raw = _read_bounded_stream(resp, MAX_RESPONSE_BYTES)
                encoding = (resp.headers.get("Content-Encoding") or "").strip().lower()
                raw = _decompress_bounded(raw, encoding, MAX_RESPONSE_BYTES)
                return raw, final_url
        except urllib.error.HTTPError as exc:
            last_exc = exc
            try:
                exc.close()
            except Exception:
                pass
            if exc.code in (429, 502, 503, 504) and attempt == 0:
                time.sleep(0.7)
                continue
            raise
    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"HTTP fetch failed unexpectedly for {url}")


def _http_get_bytes(
    url: str,
    timeout: int = FETCH_TIMEOUT_SECONDS,
    accept: str = DEFAULT_ACCEPT,
    allowed_hosts: set[str] | frozenset[str] | None = None,
) -> bytes:
    raw, _ = _http_get_bytes_with_url(
        url,
        timeout=timeout,
        accept=accept,
        allowed_hosts=allowed_hosts,
    )
    return raw


def _http_get_json(
    url: str,
    timeout: int = FETCH_TIMEOUT_SECONDS,
    allowed_hosts: set[str] | frozenset[str] | None = None,
) -> Any:
    raw = _http_get_bytes(url, timeout=timeout, accept=DEFAULT_ACCEPT, allowed_hosts=allowed_hosts)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("utf-8", errors="replace").lstrip("\ufeff")
    return json.loads(text)


_XML_ENTITY_BYTES_RE = re.compile(rb"<!\s*entity\b", re.IGNORECASE)
_XML_ENTITY_STR_RE = re.compile(r"<!\s*entity\b", re.IGNORECASE)


def _parse_xml_tolerant(raw_bytes: bytes) -> ET.Element:
    stripped_head = raw_bytes.lstrip(b"\xef\xbb\xbf \t\r\n")
    lower_head = stripped_head[:64].lower()
    if lower_head.startswith(b"<!doctype html") or lower_head.startswith(b"<html"):
        raise ValueError("Response is HTML, not an RSS/Atom XML feed")
    if _XML_ENTITY_BYTES_RE.search(stripped_head):
        raise ValueError("XML ENTITY declarations are forbidden")
    try:
        return ET.fromstring(stripped_head)
    except ET.ParseError:
        pass

    # Detect declared XML encoding if present (e.g. Shift_JIS / EUC-JP)
    head_ascii = stripped_head[:256].decode("ascii", errors="ignore")
    enc_match = re.search(r'encoding=["\']([^"\']+)["\']', head_ascii, re.IGNORECASE)
    encodings: list[str] = []
    if enc_match:
        encodings.append(enc_match.group(1).strip())
    encodings.extend(["utf-8-sig", "utf-8", "cp932", "shift_jis", "latin-1"])

    last_err: Exception | None = None
    for enc in encodings:
        try:
            text = stripped_head.decode(enc, errors="replace")
            if _XML_ENTITY_STR_RE.search(text):
                raise ValueError("XML ENTITY declarations are forbidden")
            text = _XML_CTRL_RE.sub("", text)
            # Strip XML encoding declaration so ET parses decoded unicode string as UTF-8
            text = re.sub(r"<\?xml\b[^>]*\?>", "", text, count=1).lstrip("\ufeff \t\r\n")
            return ET.fromstring(text.encode("utf-8"))
        except ValueError:
            raise
        except Exception as exc:
            last_err = exc
    raise ET.ParseError(f"Unable to parse XML feed: {last_err}")


def _child_text(parent: ET.Element, names: tuple[str, ...]) -> str:
    for child in parent:
        if _local_tag(child.tag) in names:
            txt = "".join(child.itertext()).strip()
            if txt:
                return txt
    return ""


def _extract_atom_link(entry: ET.Element) -> str:
    fallback = ""
    for child in entry:
        if _local_tag(child.tag) != "link":
            continue
        href = (child.attrib.get("href") or "").strip()
        if not href:
            href = "".join(child.itertext()).strip()
        if not href:
            continue
        rel = (child.attrib.get("rel") or "alternate").strip().lower()
        if rel == "alternate":
            return href
        if not fallback:
            fallback = href
    return fallback


def _extract_author(elem: ET.Element) -> str:
    for child in elem:
        ltag = _local_tag(child.tag)
        if ltag == "author":
            for sub in child:
                if _local_tag(sub.tag) == "name":
                    name = "".join(sub.itertext()).strip()
                    if name:
                        return name
            txt = "".join(child.itertext()).strip()
            if txt:
                return txt
        elif ltag == "creator":
            txt = "".join(child.itertext()).strip()
            if txt:
                return txt
    return ""


def _fetch_rss_source(source: dict[str, Any], timeout: int) -> list[dict[str, Any]]:
    raw, final_url = _http_get_bytes_with_url(
        str(source["url"]),
        timeout=timeout,
        accept=DEFAULT_ACCEPT,
    )
    root = _parse_xml_tolerant(raw)
    root_tag = _local_tag(root.tag)
    items_out: list[dict[str, Any]] = []
    now_ref = now_cst()

    if root_tag == "feed":
        # Atom feed (e.g., Reddit .rss, The Verge)
        entries = [el for el in root if _local_tag(el.tag) == "entry"]
        for rank, entry in enumerate(entries[:MAX_ITEMS_PER_SOURCE]):
            try:
                title = _strip_html(_child_text(entry, ("title",)), max_chars=240)
                raw_link = _extract_atom_link(entry)
                link = urllib.parse.urljoin(final_url, raw_link) if raw_link else ""
                if not title or not is_safe_public_url(link):
                    continue
                raw_summary = _child_text(entry, ("summary", "content", "description"))
                summary = _strip_html(raw_summary, max_chars=SUMMARY_MAX_CHARS)
                pub_raw = _child_text(entry, ("published", "updated", "date"))
                pub_dt = _clamp_future_dt(_parse_any_datetime(pub_raw), now_ref)
                author = _strip_html(_extract_author(entry), max_chars=80)
                items_out.append(
                    {
                        "title": title,
                        "url": link,
                        "summary": summary,
                        "published_at_cst": fmt_cst(pub_dt) if pub_dt else "",
                        "author": author,
                        "score": None,
                        "comments": None,
                        "stars_today": None,
                        "_rank": rank,
                    }
                )
            except Exception:
                continue
        return items_out

    # RSS 2.0 (./channel/item) or RSS 1.0/RDF (./item)
    rss_items: list[ET.Element] = []
    for child in root:
        ltag = _local_tag(child.tag)
        if ltag == "channel":
            rss_items.extend(sub for sub in child if _local_tag(sub.tag) == "item")
        elif ltag == "item":
            rss_items.append(child)

    for rank, item in enumerate(rss_items[:MAX_ITEMS_PER_SOURCE]):
        try:
            title = _strip_html(_child_text(item, ("title",)), max_chars=240)
            raw_link = _child_text(item, ("link",))
            link = urllib.parse.urljoin(final_url, raw_link) if raw_link else ""
            if not is_safe_public_url(link):
                guid = _child_text(item, ("guid",))
                guid_url = urllib.parse.urljoin(final_url, guid) if guid else ""
                if is_safe_public_url(guid_url):
                    link = guid_url
            if not title or not is_safe_public_url(link):
                continue
            raw_summary = _child_text(item, ("description", "encoded", "summary", "content"))
            summary = _strip_html(raw_summary, max_chars=SUMMARY_MAX_CHARS)
            pub_raw = _child_text(item, ("pubdate", "date", "published", "updated"))
            pub_dt = _clamp_future_dt(_parse_any_datetime(pub_raw), now_ref)
            author = _strip_html(_extract_author(item), max_chars=80)
            items_out.append(
                {
                    "title": title,
                    "url": link,
                    "summary": summary,
                    "published_at_cst": fmt_cst(pub_dt) if pub_dt else "",
                    "author": author,
                    "score": None,
                    "comments": None,
                    "stars_today": None,
                    "_rank": rank,
                }
            )
        except Exception:
            continue
    return items_out


def _fetch_hn_source(source: dict[str, Any], timeout: int) -> list[dict[str, Any]]:
    feed_url = str(source["url"]).strip()
    allowed = FIXED_API_ALLOWED_HOSTS["hn_api"]
    ids_data = _http_get_json(feed_url, timeout=timeout, allowed_hosts=allowed)
    if not isinstance(ids_data, list):
        raise ValueError(f"HN stories response from {feed_url} is not a JSON list")
    hn_limit = min(MAX_ITEMS_PER_SOURCE, HN_MAX_ITEMS_PER_SOURCE)
    story_ids: list[int] = []
    for raw_id in ids_data[:hn_limit]:
        sid_int = _safe_int(raw_id, None, min_value=1)
        if sid_int is not None:
            story_ids.append(sid_int)
    if not story_ids:
        return []

    parsed_feed = urllib.parse.urlsplit(feed_url)
    base_path = parsed_feed.path.rsplit("/", 1)[0] if "/" in parsed_feed.path else "/v0"
    item_base = urllib.parse.urlunsplit((parsed_feed.scheme, parsed_feed.netloc, base_path, "", ""))

    def _fetch_one(sid: int) -> dict[str, Any] | None:
        try:
            item = _http_get_json(
                f"{item_base}/item/{sid}.json",
                timeout=min(timeout, 10),
                allowed_hosts=allowed,
            )
            if not isinstance(item, dict):
                return None
            return item
        except Exception:
            return None

    raw_items: list[dict[str, Any] | None] = [None] * len(story_ids)
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        fut_map = {pool.submit(_fetch_one, sid): idx for idx, sid in enumerate(story_ids)}
        for fut in concurrent.futures.as_completed(fut_map):
            raw_items[fut_map[fut]] = fut.result()

    now_ref = now_cst()
    items_out: list[dict[str, Any]] = []
    for rank, item in enumerate(raw_items):
        if not item:
            continue
        try:
            sid = _safe_int(item.get("id"), None, min_value=1)
            if sid is None:
                continue
            title = _strip_html(str(item.get("title") or ""), max_chars=240)
            if not title:
                continue
            discussion_url = f"https://news.ycombinator.com/item?id={sid}"
            link = str(item.get("url") or "").strip()
            if not is_safe_public_url(link):
                link = discussion_url
            score = _safe_int(item.get("score"), 0, min_value=0)
            comments = _safe_int(item.get("descendants"), 0, min_value=0)
            pub_dt = _clamp_future_dt(_parse_any_datetime(item.get("time")), now_ref)
            text_body = _strip_html(str(item.get("text") or ""), max_chars=SUMMARY_MAX_CHARS)
            summary = text_body if text_body else f"Hacker News 热度 {score or 0} 分 · {comments or 0} 条讨论"
            items_out.append(
                {
                    "title": title,
                    "url": link,
                    "discussion_url": discussion_url,
                    "summary": summary,
                    "published_at_cst": fmt_cst(pub_dt) if pub_dt else "",
                    "author": str(item.get("by") or ""),
                    "score": score,
                    "comments": comments,
                    "stars_today": None,
                    "_rank": rank,
                }
            )
        except Exception:
            continue
    return items_out


def _fetch_v2ex_source(source: dict[str, Any], timeout: int) -> list[dict[str, Any]]:
    data = _http_get_json(
        str(source["url"]),
        timeout=timeout,
        allowed_hosts=FIXED_API_ALLOWED_HOSTS["v2ex_api"],
    )
    if not isinstance(data, list):
        raise ValueError("V2EX hot response is not a JSON list")

    now_ref = now_cst()
    items_out: list[dict[str, Any]] = []
    for rank, topic in enumerate(data[:MAX_ITEMS_PER_SOURCE]):
        if not isinstance(topic, dict):
            continue
        try:
            title = _strip_html(str(topic.get("title") or ""), max_chars=240)
            link = str(topic.get("url") or "").strip()
            if not title or not is_safe_public_url(link):
                continue
            replies = _safe_int(topic.get("replies"), 0, min_value=0)
            pub_dt = _clamp_future_dt(_parse_any_datetime(topic.get("created")), now_ref)
            content = _strip_html(str(topic.get("content") or ""), max_chars=SUMMARY_MAX_CHARS)
            member = topic.get("member")
            author = str(member.get("username") or "") if isinstance(member, dict) else ""
            node = topic.get("node")
            node_title = str(node.get("title") or "") if isinstance(node, dict) else ""
            if not content:
                content = f"V2EX [{node_title or '热议'}] · {replies or 0} 条回复"
            items_out.append(
                {
                    "title": title,
                    "url": link,
                    "summary": content,
                    "published_at_cst": fmt_cst(pub_dt) if pub_dt else "",
                    "author": author,
                    "score": None,
                    "comments": replies,
                    "stars_today": None,
                    "_rank": rank,
                }
            )
        except Exception:
            continue
    return items_out


def _fetch_lobsters_source(source: dict[str, Any], timeout: int) -> list[dict[str, Any]]:
    data = _http_get_json(
        str(source["url"]),
        timeout=timeout,
        allowed_hosts=FIXED_API_ALLOWED_HOSTS["lobsters_api"],
    )
    if not isinstance(data, list):
        raise ValueError("Lobsters response is not a JSON list")

    now_ref = now_cst()
    items_out: list[dict[str, Any]] = []
    for rank, story in enumerate(data[:MAX_ITEMS_PER_SOURCE]):
        if not isinstance(story, dict):
            continue
        try:
            title = _strip_html(str(story.get("title") or ""), max_chars=240)
            if not title:
                continue
            discussion_url = str(story.get("comments_url") or story.get("short_id_url") or "").strip()
            if not is_safe_public_url(discussion_url):
                discussion_url = ""
            link = str(story.get("url") or "").strip()
            if not is_safe_public_url(link):
                short_url = str(story.get("short_id_url") or "").strip()
                link = short_url if is_safe_public_url(short_url) else discussion_url
            if not is_safe_public_url(link):
                continue

            score = _safe_int(story.get("score"), 0, min_value=0)
            comments = _safe_int(story.get("comment_count"), 0, min_value=0)
            pub_dt = _clamp_future_dt(_parse_any_datetime(story.get("created_at")), now_ref)

            sub = story.get("submitter_user")
            if isinstance(sub, dict):
                author = str(sub.get("username") or "").strip()
            elif isinstance(sub, str):
                author = sub.strip()
            else:
                author = ""

            raw_tags = story.get("tags")
            tags = [str(t).strip() for t in raw_tags if isinstance(t, str) and t.strip()] if isinstance(raw_tags, list) else []
            tag_prefix = f"[{'/'.join(tags[:4])}] " if tags else ""

            desc_raw = str(story.get("description_plain") or story.get("description") or "").strip()
            desc_clean = _strip_html(desc_raw, max_chars=SUMMARY_MAX_CHARS)
            if desc_clean:
                summary = f"{tag_prefix}{desc_clean}"
                if len(summary) > SUMMARY_MAX_CHARS:
                    summary = summary[: SUMMARY_MAX_CHARS - 1].rstrip() + "…"
            else:
                summary = f"{tag_prefix}Lobsters 热度 {score or 0} 分 · {comments or 0} 条讨论"

            item_entry: dict[str, Any] = {
                "title": title,
                "url": link,
                "summary": summary,
                "published_at_cst": fmt_cst(pub_dt) if pub_dt else "",
                "author": author,
                "score": score,
                "comments": comments,
                "stars_today": None,
                "_rank": rank,
            }
            if discussion_url:
                item_entry["discussion_url"] = discussion_url
            items_out.append(item_entry)
        except Exception:
            continue
    return items_out


def _fetch_github_trending_source(source: dict[str, Any], timeout: int) -> list[dict[str, Any]]:
    raw = _http_get_bytes(
        str(source["url"]),
        timeout=timeout,
        accept="text/html, application/xhtml+xml;q=0.9, */*;q=0.8",
        allowed_hosts=FIXED_API_ALLOWED_HOSTS["github_trending"],
    )
    page = raw.decode("utf-8-sig", errors="replace")
    articles = re.findall(
        r'<article\b[^>]*class="[^"]*Box-row[^"]*"[^>]*>(.*?)</article>',
        page,
        flags=re.DOTALL | re.IGNORECASE,
    )
    now_iso = fmt_cst()
    items_out: list[dict[str, Any]] = []
    for rank, art in enumerate(articles[:MAX_ITEMS_PER_SOURCE]):
        try:
            repo_match = re.search(
                r'<h2[^>]*>.*?<a[^>]*href="(/[^"]+)"',
                art,
                flags=re.DOTALL | re.IGNORECASE,
            )
            if not repo_match:
                continue
            repo_name = repo_match.group(1).strip().lstrip("/")
            if "/" not in repo_name:
                continue
            url = f"https://github.com/{repo_name}"
            if not is_safe_public_url(url):
                continue

            desc_match = re.search(r"<p[^>]*>(.*?)</p>", art, flags=re.DOTALL | re.IGNORECASE)
            description = _strip_html(desc_match.group(1), max_chars=SUMMARY_MAX_CHARS) if desc_match else ""

            lang_match = re.search(
                r'itemprop="programmingLanguage"[^>]*>(.*?)</span>',
                art,
                flags=re.DOTALL | re.IGNORECASE,
            )
            language = _strip_html(lang_match.group(1), max_chars=40) if lang_match else ""

            stars_match = re.search(r"([\d,]+)\s+stars\s+today", art, flags=re.IGNORECASE)
            stars_today: int | None = None
            if stars_match:
                stars_today = _safe_int(stars_match.group(1), None, min_value=0)

            title = f"{repo_name} ({language})" if language else repo_name
            summary = description or (
                f"GitHub Trending · 今日新增 {stars_today} Stars" if stars_today is not None else "GitHub 今日趋势项目"
            )
            items_out.append(
                {
                    "title": title,
                    "repo": repo_name,
                    "url": url,
                    "summary": summary,
                    "published_at_cst": "",
                    "observed_at_cst": now_iso,
                    "author": repo_name.split("/", 1)[0],
                    "score": stars_today,
                    "comments": None,
                    "stars_today": stars_today,
                    "language": language,
                    "_rank": rank,
                }
            )
        except Exception:
            continue
    if not items_out:
        raise ValueError("Parsed 0 repositories from GitHub Trending HTML")
    return items_out


def _compute_hot_score(
    *,
    weight: float,
    score: int | None,
    comments: int | None,
    published_at_cst: str,
    rank: int,
    now_dt: datetime,
) -> float:
    has_metrics = (score is not None) or (comments is not None)
    if has_metrics:
        s_val = max(0.0, float(score)) if score is not None else 0.0
        c_val = max(0.0, float(comments)) if comments is not None else 0.0
        engagement = s_val + c_val * 1.5
        score_bonus = min(60.0, math.log1p(engagement) * 9.0) if engagement > 0 else 0.0
    else:
        # Unknown engagement (e.g. RSS without vote/comment metrics): modest neutral rank baseline
        score_bonus = max(0.0, 12.0 - rank * 0.6)

    pub_dt = _parse_any_datetime(published_at_cst)
    if pub_dt is not None:
        if pub_dt > now_dt:
            pub_dt = now_dt
        age_hours = max(0.0, (now_dt - pub_dt).total_seconds() / 3600.0)
        recency_bonus = max(0.0, 30.0 * (1.0 - min(age_hours, 72.0) / 72.0))
    else:
        recency_bonus = 10.0

    safe_weight = weight if (isinstance(weight, (int, float)) and math.isfinite(weight) and weight > 0) else 1.0
    return round(safe_weight * (100.0 + score_bonus + recency_bonus), 1)


def _fetch_single_source(
    source: dict[str, Any],
    timeout: int,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    src_id = str(source.get("id") or "unknown")
    src_name = str(source.get("name") or src_id)
    track = str(source.get("track") or "")
    mode = str(source.get("mode") or "rss").strip().lower()
    url = str(source.get("url") or "").strip()

    status_entry: dict[str, Any] = {
        "id": src_id,
        "name": src_name,
        "track": track,
        "mode": mode,
        "url": url,
        "status": "ok",
        "count": 0,
        "error": "",
        "note": str(source.get("note") or ""),
    }

    if mode == "agy_search":
        status_entry["status"] = "agy_search_only"
        status_entry["note"] = status_entry["note"] or "该信源在写稿阶段按需检索补全"
        return status_entry, []

    try:
        if mode == "rss":
            raw_items = _fetch_rss_source(source, timeout=timeout)
        elif mode == "hn_api":
            raw_items = _fetch_hn_source(source, timeout=timeout)
        elif mode == "v2ex_api":
            raw_items = _fetch_v2ex_source(source, timeout=timeout)
        elif mode == "lobsters_api":
            raw_items = _fetch_lobsters_source(source, timeout=timeout)
        elif mode == "github_trending":
            raw_items = _fetch_github_trending_source(source, timeout=timeout)
        else:
            raise ValueError(f"Unsupported source mode: {mode}")

        status_entry["count"] = len(raw_items)
        if not raw_items:
            status_entry["status"] = "failed"
            status_entry["error"] = "Parsed 0 items from source"
        return status_entry, raw_items
    except urllib.error.HTTPError as exc:
        status_entry["status"] = "failed"
        status_entry["error"] = f"HTTP {exc.code}: {exc.reason}"
        return status_entry, []
    except urllib.error.URLError as exc:
        status_entry["status"] = "failed"
        status_entry["error"] = f"URLError: {exc.reason}"
        return status_entry, []
    except TimeoutError:
        status_entry["status"] = "failed"
        status_entry["error"] = f"Timeout after {timeout}s"
        return status_entry, []
    except Exception as exc:
        status_entry["status"] = "failed"
        status_entry["error"] = f"{type(exc).__name__}: {exc}"
        return status_entry, []


def fetch_hot_feeds(
    *,
    sources_path: Path = SOURCES_JSON,
    out_path: Path | None = None,
    timeout: int = FETCH_TIMEOUT_SECONDS,
    max_workers: int = FETCH_MAX_WORKERS,
) -> dict[str, Any]:
    """Fetch all enabled public hot sources concurrently and write atomic JSON snapshot."""
    now_dt = now_cst()

    # Validate output path containment upfront (fail fast before network requests)
    if out_path is not None:
        raw_out = Path(out_path)
        target_path = ensure_path_contained(FEEDS_DIR, raw_out)
    else:
        default_name = f"hot_{now_dt.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(2)}.json"
        target_path = ensure_path_contained(FEEDS_DIR, FEEDS_DIR / default_name)

    config = read_json_file_strict(sources_path)
    if not isinstance(config, dict) or not isinstance(config.get("sources"), list):
        raise ValueError(f"Invalid or missing sources config: {sources_path}")

    all_sources = [s for s in config["sources"] if isinstance(s, dict)]
    enabled_sources = [s for s in all_sources if s.get("enabled", True) is True]

    source_statuses: list[dict[str, Any]] = []
    fetchable_sources: list[dict[str, Any]] = []
    for src in enabled_sources:
        mode = str(src.get("mode") or "rss").strip().lower()
        if mode == "agy_search":
            st, _ = _fetch_single_source(src, timeout=timeout)
            source_statuses.append(st)
        else:
            fetchable_sources.append(src)

    raw_by_source: list[tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]] = []
    if fetchable_sources:
        workers = max(1, min(max_workers, len(fetchable_sources)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            fut_map = {
                pool.submit(_fetch_single_source, src, timeout): src
                for src in fetchable_sources
            }
            for fut in concurrent.futures.as_completed(fut_map):
                src = fut_map[fut]
                try:
                    st, items = fut.result()
                except Exception as exc:
                    st = {
                        "id": str(src.get("id") or "unknown"),
                        "name": str(src.get("name") or ""),
                        "track": str(src.get("track") or ""),
                        "mode": str(src.get("mode") or ""),
                        "url": str(src.get("url") or ""),
                        "status": "failed",
                        "count": 0,
                        "error": f"{type(exc).__name__}: {exc}",
                        "note": str(src.get("note") or ""),
                    }
                    items = []
                source_statuses.append(st)
                raw_by_source.append((src, st, items))

    # Preserve deterministic source order for both status report and tie-breaking
    order_index = {str(s.get("id") or ""): i for i, s in enumerate(enabled_sources)}
    source_statuses.sort(key=lambda s: order_index.get(str(s.get("id") or ""), 9999))
    raw_by_source.sort(key=lambda tup: order_index.get(str(tup[0].get("id") or ""), 9999))

    dedup: dict[str, dict[str, Any]] = {}
    for src, st, items in raw_by_source:
        if st.get("status") != "ok":
            continue
        raw_w = src.get("weight", 1.0)
        try:
            weight = float(raw_w) if not isinstance(raw_w, bool) else 1.0
        except (TypeError, ValueError):
            weight = 1.0
        if not math.isfinite(weight) or weight <= 0:
            weight = 1.0
        src_id = str(src.get("id") or "")
        src_name = str(src.get("name") or src_id)
        track = str(src.get("track") or "")
        mode = str(src.get("mode") or "rss")
        templates = [str(t) for t in src.get("templates", []) if isinstance(t, str)] if isinstance(src.get("templates"), list) else []

        for raw_item in items:
            url = str(raw_item.get("url") or "").strip()
            norm = normalize_url(url)
            if not norm:
                continue
            rank = _safe_int(raw_item.get("_rank"), 0, min_value=0) or 0
            hot_score = _compute_hot_score(
                weight=weight,
                score=raw_item.get("score"),
                comments=raw_item.get("comments"),
                published_at_cst=str(raw_item.get("published_at_cst") or ""),
                rank=rank,
                now_dt=now_dt,
            )
            entry: dict[str, Any] = {
                "title": str(raw_item.get("title") or "").strip(),
                "url": url,
                "summary": str(raw_item.get("summary") or "").strip(),
                "source_id": src_id,
                "source_name": src_name,
                "track": track,
                "mode": mode,
                "templates": templates,
                "author": str(raw_item.get("author") or "").strip(),
                "published_at_cst": str(raw_item.get("published_at_cst") or ""),
                "score": raw_item.get("score"),
                "comments": raw_item.get("comments"),
                "stars_today": raw_item.get("stars_today"),
                "hot_score": hot_score,
            }
            if raw_item.get("observed_at_cst"):
                entry["observed_at_cst"] = raw_item["observed_at_cst"]
            if raw_item.get("discussion_url"):
                entry["discussion_url"] = raw_item["discussion_url"]
            if raw_item.get("repo"):
                entry["repo"] = raw_item["repo"]
            if raw_item.get("language"):
                entry["language"] = raw_item["language"]

            existing = dedup.get(norm)
            if existing is None:
                dedup[norm] = entry
            else:
                new_key = (
                    entry["hot_score"],
                    entry["published_at_cst"],
                    -order_index.get(src_id, 9999),
                    entry["title"],
                )
                old_key = (
                    existing["hot_score"],
                    existing["published_at_cst"],
                    -order_index.get(str(existing.get("source_id") or ""), 9999),
                    existing["title"],
                )
                if new_key > old_key:
                    # Preserve discussion_url if existing had one and replacement doesn't
                    if existing.get("discussion_url") and not entry.get("discussion_url"):
                        entry["discussion_url"] = existing["discussion_url"]
                    dedup[norm] = entry
                elif entry.get("discussion_url") and not existing.get("discussion_url"):
                    existing["discussion_url"] = entry["discussion_url"]

    merged_items = list(dedup.values())
    merged_items.sort(
        key=lambda x: (float(x.get("hot_score") or 0.0), str(x.get("published_at_cst") or ""), str(x.get("title") or "")),
        reverse=True,
    )

    ok_count = sum(1 for s in source_statuses if s["status"] == "ok")
    failed_count = sum(1 for s in source_statuses if s["status"] == "failed")
    agy_only_count = sum(1 for s in source_statuses if s["status"] == "agy_search_only")
    fetchable_count = len(fetchable_sources)
    all_failed = fetchable_count > 0 and ok_count == 0

    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "fetched_at_cst": fmt_cst(now_dt),
        "summary": {
            "total_enabled": len(enabled_sources),
            "fetchable_sources": fetchable_count,
            "ok": ok_count,
            "failed": failed_count,
            "agy_search_only": agy_only_count,
            "items": len(merged_items),
            "all_failed": all_failed,
        },
        "sources": source_statuses,
        "items": merged_items,
    }
    write_json_atomic(target_path, payload)
    payload["_output_path"] = str(target_path)
    return payload


def load_template(template_id: str) -> dict[str, Any]:
    if not is_valid_id(template_id):
        raise ValueError(f"Invalid template_id: {template_id!r} (must match ^[a-z0-9_-]{{1,64}}$)")
    tpl_path = ensure_path_contained(TEMPLATES_DIR, TEMPLATES_DIR / f"{template_id}.json")
    if not tpl_path.is_file():
        raise FileNotFoundError(f"Template not found: {template_id}")
    try:
        data = read_json_file_strict(tpl_path)
    except (json.JSONDecodeError, OSError) as exc:
        raise ValueError(f"Corrupt template JSON: {tpl_path.name} ({exc})") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Corrupt template JSON: {tpl_path.name}")
    data.setdefault("id", template_id)
    return data


def _extract_required_human_slot_specs(template: dict[str, Any] | None) -> tuple[set[str], set[int]]:
    req_ids: set[str] = set()
    req_indices: set[int] = set()
    if not isinstance(template, dict):
        return req_ids, req_indices
    tpl_sections = template.get("sections")
    if isinstance(tpl_sections, list):
        for idx, sec in enumerate(tpl_sections):
            if isinstance(sec, dict) and sec.get("has_human_slot") is True:
                req_indices.add(idx)
                sec_id = str(sec.get("id") or "").strip()
                if sec_id:
                    req_ids.add(sec_id)
    return req_ids, req_indices


def is_human_slots_enabled(draft: Any = None, brief: Any = None) -> bool:
    """Return whether required human opinion slots are enabled for a draft (default: False)."""
    if isinstance(draft, dict) and isinstance(draft.get("include_human_slots"), bool):
        return bool(draft["include_human_slots"])
    if isinstance(brief, dict) and isinstance(brief.get("include_human_slots"), bool):
        return bool(brief["include_human_slots"])
    return False


def count_unfilled_human_slots(
    draft: Any,
    template: dict[str, Any] | None = None,
    *,
    require_slots: bool | None = None,
) -> int:
    """Count unfilled human slots (literal `【✍️人工观点位` placeholders, plus empty required slots when enabled)."""
    if not isinstance(draft, dict):
        return 0
    total = 0
    for top_key in ("subtitle_lead", "outro_question"):
        val = draft.get(top_key)
        if isinstance(val, str) and val:
            total += len(HUMAN_SLOT_RE.findall(val))

    enforce_required = (
        bool(require_slots)
        if require_slots is not None
        else bool(draft.get("include_human_slots") is True)
    )
    req_ids, req_indices = _extract_required_human_slot_specs(template) if enforce_required else (set(), set())
    sections = draft.get("sections")
    if isinstance(sections, list):
        for idx, sec in enumerate(sections):
            if not isinstance(sec, dict):
                continue
            slot_val = sec.get("human_slot")
            slot_str = slot_val.strip() if isinstance(slot_val, str) else ""
            placeholder_hits = 0
            for field in ("heading", "body", "callout", "human_slot"):
                val = sec.get(field)
                if isinstance(val, str) and val:
                    placeholder_hits += len(HUMAN_SLOT_RE.findall(val))
            total += placeholder_hits

            if enforce_required and sec.get("has_human_slot") is not False:
                sec_id = str(sec.get("id") or "").strip()
                requires_slot = (
                    (bool(sec_id) and sec_id in req_ids)
                    or (not sec_id and idx in req_indices)
                    or (not req_ids and idx in req_indices)
                    or (sec.get("has_human_slot") is True)
                )
                if requires_slot and not slot_str:
                    total += 1
    return total


def _resolve_selected_title(draft: dict[str, Any]) -> tuple[str, list[str]]:
    """Resolve selected title by original index BEFORE filtering empty candidate strings."""
    raw_titles = draft.get("titles")
    sel_raw = draft.get("selected_title_index", 0)
    if isinstance(sel_raw, bool):
        sel_idx = 0
    else:
        try:
            sel_idx = int(sel_raw)
        except (TypeError, ValueError):
            sel_idx = 0

    selected = ""
    alt_titles: list[str] = []
    if isinstance(raw_titles, list) and raw_titles:
        if 0 <= sel_idx < len(raw_titles):
            cand = raw_titles[sel_idx]
            if isinstance(cand, str):
                selected = cand.strip()
        alt_titles = [
            t.strip()
            for i, t in enumerate(raw_titles)
            if i != sel_idx and isinstance(t, str) and t.strip()
        ]
    if not selected:
        fallback = draft.get("title")
        if isinstance(fallback, str) and fallback.strip():
            selected = fallback.strip()
    return selected, alt_titles


def _collect_valid_public_sources(draft: dict[str, Any]) -> list[dict[str, str]]:
    """Extract sources supporting both dict (`url`, `label`/`name`) and legacy string URLs."""
    valid: list[dict[str, str]] = []
    raw_sources = draft.get("sources")
    if not isinstance(raw_sources, list):
        return valid
    for src in raw_sources:
        if isinstance(src, dict):
            url = str(src.get("url") or "").strip()
            label = str(src.get("label") or src.get("name") or "").strip()
            if is_safe_public_url(url):
                valid.append({"label": label or url, "url": url})
        elif isinstance(src, str):
            url = src.strip()
            if is_safe_public_url(url):
                valid.append({"label": url, "url": url})
    return valid


def evaluate_draft_compliance(
    draft: dict[str, Any],
    template: dict[str, Any] | None = None,
    brief: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate live compliance metrics & strict PASS / WARN / BLOCKED verdict for a draft."""
    if not isinstance(draft, dict):
        return {
            "status": "BLOCKED",
            "fact_anchored": False,
            "redline_clear": False,
            "fact_anchored_raw": None,
            "redline_clear_raw": None,
            "source_linked": False,
            "has_title": False,
            "has_body": False,
            "valid_sources_count": 0,
            "ai_cliche_count": 0,
            "ai_cliche_hits": [],
            "include_human_slots": False,
            "unfilled_human_slots": 0,
            "reasons": ["草稿数据不是合法 JSON 对象"],
            "notes": "",
        }

    selected_title, _ = _resolve_selected_title(draft)
    has_title = bool(selected_title)

    sections = draft.get("sections")
    has_body = isinstance(sections, list) and any(
        isinstance(sec, dict) and isinstance(sec.get("body"), str) and bool(sec["body"].strip())
        for sec in sections
    )

    valid_sources = _collect_valid_public_sources(draft)
    source_linked = len(valid_sources) > 0

    # Scan AI cliches against template banned_ai_words or defaults
    raw_banned = (template or {}).get("banned_ai_words") if isinstance(template, dict) else None
    if isinstance(raw_banned, list):
        banned_words = list(dict.fromkeys(str(w).strip() for w in raw_banned if isinstance(w, str) and w.strip()))
    else:
        banned_words = []
    if not banned_words:
        banned_words = list(DEFAULT_BANNED_AI_WORDS)

    scan_texts: list[str] = [selected_title]
    for top_field in ("subtitle_lead", "outro_question"):
        val = draft.get(top_field)
        if isinstance(val, str) and val.strip():
            scan_texts.append(val)
    if isinstance(sections, list):
        for sec in sections:
            if not isinstance(sec, dict):
                continue
            for field in ("heading", "body", "callout", "human_slot"):
                val = sec.get(field)
                if isinstance(val, str) and val.strip():
                    scan_texts.append(val)
    combined_text = "\n".join(scan_texts)

    ai_cliche_count = 0
    ai_cliche_hits: list[str] = []
    for word in banned_words:
        cnt = combined_text.count(word)
        if cnt > 0:
            ai_cliche_count += cnt
            ai_cliche_hits.append(word)

    slots_enabled = is_human_slots_enabled(draft, brief)
    unfilled_human_slots = count_unfilled_human_slots(draft, template=template, require_slots=slots_enabled)

    raw_cc = draft.get("compliance_check") if isinstance(draft.get("compliance_check"), dict) else {}
    raw_fact = raw_cc.get("fact_anchored")
    raw_redline = raw_cc.get("redline_clear")
    fact_anchored_raw: bool | None = raw_fact if isinstance(raw_fact, bool) else None
    redline_clear_raw: bool | None = raw_redline if isinstance(raw_redline, bool) else None
    upstream_status = str(raw_cc.get("status") or "").strip().upper()
    upstream_notes = str(raw_cc.get("notes") or "").strip()

    blocked_reasons: list[str] = []
    warn_reasons: list[str] = []

    if upstream_status == "BLOCKED":
        detail = f"：{upstream_notes}" if upstream_notes else ""
        blocked_reasons.append(f"撰稿自检已标记为 BLOCKED（阻断发布）{detail}")
    if redline_clear_raw is False:
        blocked_reasons.append("未通过四不碰合规红线检查（redline_clear=false）")
    if fact_anchored_raw is False:
        blocked_reasons.append("未通过公开信源事实锚定核查（fact_anchored=false）")
    if not has_title:
        blocked_reasons.append("缺少有效主标题（当前选中的标题为空）")
    if not has_body:
        blocked_reasons.append("缺少有效正文内容（所有章节正文均为空）")
    if not source_linked:
        blocked_reasons.append("缺少至少 1 条有效公开信源链接（已剔除非公开/回环/带凭据 URL）")

    if unfilled_human_slots > 0:
        warn_reasons.append(f"仍有 {unfilled_human_slots} 处人工观点位待填写（含占位符或留空的必填观点位）")
    if ai_cliche_count > 0:
        preview = "、".join(ai_cliche_hits[:5])
        warn_reasons.append(f"检测到 {ai_cliche_count} 处 AI 套话（{preview}），建议改写为具体事实或口语")
    if fact_anchored_raw is None:
        warn_reasons.append("缺少明确的事实锚定自检标记（fact_anchored 未设为 true），发布前请人工复核")
    if redline_clear_raw is None:
        warn_reasons.append("缺少明确的合规红线自检标记（redline_clear 未设为 true），发布前请人工复核")

    if blocked_reasons:
        status = "BLOCKED"
        reasons = blocked_reasons + warn_reasons
    elif warn_reasons:
        status = "WARN"
        reasons = warn_reasons
    else:
        status = "PASS"
        reasons = []

    return {
        "status": status,
        "fact_anchored": fact_anchored_raw is True,
        "redline_clear": redline_clear_raw is True,
        "fact_anchored_raw": fact_anchored_raw,
        "redline_clear_raw": redline_clear_raw,
        "source_linked": source_linked,
        "has_title": has_title,
        "has_body": has_body,
        "valid_sources_count": len(valid_sources),
        "ai_cliche_count": ai_cliche_count,
        "ai_cliche_hits": ai_cliche_hits,
        "include_human_slots": slots_enabled,
        "unfilled_human_slots": unfilled_human_slots,
        "reasons": reasons,
        "notes": upstream_notes,
    }


def prepare_draft_brief(
    template_id: str,
    platform: str = "wechat",
    materials: list[Any] | None = None,
    user_angle: str = "",
    include_human_slots: bool = False,
) -> dict[str, Any]:
    """Create a fresh draft folder and atomic `brief.json` inside `tabloid/drafts/<draft_id>/`."""
    tpl = load_template(template_id)
    include_slots = bool(include_human_slots)
    brief_tpl = json.loads(json.dumps(tpl))
    tpl_sections = brief_tpl.get("sections")
    if isinstance(tpl_sections, list):
        if not include_slots:
            for sec in tpl_sections:
                if isinstance(sec, dict):
                    sec["has_human_slot"] = False
        else:
            has_any_slot = any(isinstance(sec, dict) and sec.get("has_human_slot") is True for sec in tpl_sections)
            if not has_any_slot and tpl_sections:
                pick_indices = {len(tpl_sections) - 1}
                if len(tpl_sections) >= 2:
                    pick_indices.add(1 if len(tpl_sections) > 2 else 0)
                for i, sec in enumerate(tpl_sections):
                    if isinstance(sec, dict) and i in pick_indices:
                        sec["has_human_slot"] = True

    tpl_guardrails = brief_tpl.get("guardrails")
    if isinstance(tpl_guardrails, list):
        cleaned_guardrails = [
            g for g in tpl_guardrails if isinstance(g, str) and "人工观点位" not in g
        ]
        if include_slots:
            cleaned_guardrails.append(
                "已开启人工观点位：在模板标记 has_human_slot=true 的章节保留 2-3 处【✍️人工观点位：...】填空提示供作者补充真人视角"
            )
        else:
            cleaned_guardrails.append(
                '人工观点位已关闭：直接一次性写透观点与完整成稿，所有章节的 human_slot 必须为空字符串 ""，严禁输出任何【✍️人工观点位】占位符'
            )
        brief_tpl["guardrails"] = cleaned_guardrails
    plat = str(platform or tpl.get("platform") or "wechat").strip().lower()
    if plat not in ALLOWED_PLATFORMS:
        raise ValueError(f"Invalid platform: {plat!r} (allowed: {', '.join(sorted(ALLOWED_PLATFORMS))})")

    cleaned_materials: list[dict[str, Any]] = []
    if isinstance(materials, list):
        for idx, item in enumerate(materials):
            if isinstance(item, dict):
                title = str(item.get("title") or "").strip()
                url = str(item.get("url") or "").strip()
                discussion_url = str(item.get("discussion_url") or "").strip()
                summary = str(item.get("summary") or "").strip()
                if not (title or url or summary):
                    continue
                if url:
                    ok_url, reason = validate_public_http_url(url, resolve_dns=False)
                    if not ok_url:
                        raise ValueError(f"materials[{idx}].url rejected ({reason}): {url!r}")
                if discussion_url:
                    ok_disc, d_reason = validate_public_http_url(discussion_url, resolve_dns=False)
                    if not ok_disc:
                        raise ValueError(f"materials[{idx}].discussion_url rejected ({d_reason}): {discussion_url!r}")
                mat_entry: dict[str, Any] = {
                    "title": title,
                    "url": url,
                    "summary": summary,
                    "source_name": str(item.get("source_name") or item.get("source") or "").strip(),
                    "track": str(item.get("track") or "").strip(),
                    "published_at_cst": str(item.get("published_at_cst") or "").strip(),
                }
                mode_val = str(item.get("mode") or "").strip()
                if mode_val:
                    mat_entry["mode"] = mode_val
                if discussion_url:
                    mat_entry["discussion_url"] = discussion_url
                cleaned_materials.append(mat_entry)
            elif isinstance(item, str) and item.strip():
                cleaned_materials.append(
                    {
                        "title": item.strip(),
                        "url": "",
                        "summary": "",
                        "source_name": "manual",
                        "track": "",
                        "published_at_cst": "",
                    }
                )

    angle_clean = str(user_angle or "").strip()
    if not cleaned_materials and not angle_clean:
        raise ValueError("At least one material item or non-empty 'user_angle' is required.")

    now_dt = now_cst()
    DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
    draft_id = ""
    draft_dir: Path | None = None
    for _ in range(8):
        cand_id = f"drf_{now_dt.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(4)}"
        cand_dir = ensure_path_contained(DRAFTS_DIR, DRAFTS_DIR / cand_id)
        try:
            cand_dir.mkdir(parents=False, exist_ok=False)
            draft_id = cand_id
            draft_dir = cand_dir
            break
        except FileExistsError:
            continue
    if draft_dir is None or not draft_id:
        raise OSError("Unable to allocate unique draft directory")

    brief_path = ensure_path_contained(DRAFTS_DIR, draft_dir / "brief.json")

    brief_payload: dict[str, Any] = {
        "schema_version": "1.0",
        "draft_id": draft_id,
        "created_at_cst": fmt_cst(now_dt),
        "template_id": template_id,
        "template": brief_tpl,
        "platform": plat,
        "include_human_slots": include_slots,
        "user_angle": angle_clean,
        "materials": cleaned_materials,
        "writer_prompt_path": "prompts/tabloid_writer.md",
    }
    write_json_atomic(brief_path, brief_payload)
    return {
        "draft_id": draft_id,
        "draft_dir": str(draft_dir),
        "brief_path": str(brief_path),
        "brief": brief_payload,
    }


def _strip_local_leaks(text: str) -> str:
    s = str(text or "")
    s = _URL_CRED_RE.sub("", s)
    s = _LOCAL_PATH_RE.sub("", s)
    s = _UNC_PATH_RE.sub("", s)
    s = _LOOPBACK_URL_RE.sub("", s)
    s = _LOCAL_API_RE.sub("", s)
    return s


def _strip_markdown_plain(text: str) -> str:
    """Convert light Markdown to crisp plain text without mangling inline `##`."""
    s = _strip_local_leaks(text)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    # Headings: strip leading # markers only (preserve literal inline ##)
    s = re.sub(r"(?m)^\s*#{1,6}\s+", "", s)
    # Blockquotes
    s = re.sub(r"(?m)^\s*>\s?", "", s)
    # Markdown links [label](url) -> label (url)
    def _plain_link(match: re.Match[str]) -> str:
        label = match.group(1).strip()
        url = match.group(2).strip()
        if is_safe_public_url(url):
            return f"{label}（{url}）"
        return label

    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", _plain_link, s)
    # Bold / italic / strikethrough / inline code
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"__([^_]+)__", r"\1", s)
    s = re.sub(r"~~([^~]+)~~", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    # Remove stray unmatched bold markers without touching inline ##
    s = s.replace("**", "")
    # Tidy horizontal rules
    s = re.sub(r"(?m)^\s*[-*_]{3,}\s*$", "", s)
    return s.strip()


def _inline_md_to_wechat_html(text: str, accent: str) -> str:
    """Render safe inline Markdown (bold, code, links) using 100% inline styles."""
    clean = _strip_local_leaks(text)
    clean = re.sub(r"(?m)^\s*#{1,6}\s+", "", clean)
    placeholders: list[str] = []

    def _stash(frag: str) -> str:
        idx = len(placeholders)
        placeholders.append(frag)
        return f"\x00WPH{idx}\x00"

    def _repl_link(m: re.Match[str]) -> str:
        label = html.escape(m.group(1).strip(), quote=True)
        url = m.group(2).strip()
        if not is_safe_public_url(url):
            return _stash(label)
        return _stash(
            f'<a href="{html.escape(url, quote=True)}" style="color: {accent}; text-decoration: underline;">{label}</a>'
        )

    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", _repl_link, clean)
    s = re.sub(
        r"`([^`]+)`",
        lambda m: _stash(
            f'<code style="font-family: Consolas, Menlo, monospace; font-size: 14px; background-color: #f3f4f6; color: #111827; padding: 1px 5px; border-radius: 3px;">{html.escape(m.group(1), quote=True)}</code>'
        ),
        s,
    )
    s = re.sub(
        r"\*\*([^*]+)\*\*",
        lambda m: _stash(f'<strong style="color: #111111; font-weight: 700;">{html.escape(m.group(1), quote=True)}</strong>'),
        s,
    )
    s = s.replace("**", "")
    s = html.escape(s, quote=True)
    for idx in range(len(placeholders) - 1, -1, -1):
        s = s.replace(f"\x00WPH{idx}\x00", placeholders[idx])
    return s


def _inline_md_to_share_html(text: str) -> str:
    clean = _strip_local_leaks(text)
    clean = re.sub(r"(?m)^\s*#{1,6}\s+", "", clean)
    placeholders: list[str] = []

    def _stash(frag: str) -> str:
        idx = len(placeholders)
        placeholders.append(frag)
        return f"\x00SPH{idx}\x00"

    def _repl_link(m: re.Match[str]) -> str:
        label = html.escape(m.group(1).strip(), quote=True)
        url = m.group(2).strip()
        if not is_safe_public_url(url):
            return _stash(label)
        return _stash(
            f'<a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{label}</a>'
        )

    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", _repl_link, clean)
    s = re.sub(r"`([^`]+)`", lambda m: _stash(f"<code>{html.escape(m.group(1), quote=True)}</code>"), s)
    s = re.sub(r"\*\*([^*]+)\*\*", lambda m: _stash(f"<strong>{html.escape(m.group(1), quote=True)}</strong>"), s)
    s = s.replace("**", "")
    s = html.escape(s, quote=True)
    for idx in range(len(placeholders) - 1, -1, -1):
        s = s.replace(f"\x00SPH{idx}\x00", placeholders[idx])
    return s


def _split_paragraphs(text: str) -> list[str]:
    norm = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not norm:
        return []
    return [line.strip() for line in norm.split("\n") if line.strip()]


def _extract_draft_parts(draft: dict[str, Any], template: dict[str, Any] | None) -> dict[str, Any]:
    main_title, alt_titles = _resolve_selected_title(draft)
    if not main_title:
        main_title = str((template or {}).get("name") or "爆款小报").strip()

    accent = sanitize_accent_color((template or {}).get("accent_color") or draft.get("accent_color"))
    template_name = str(draft.get("template_name") or (template or {}).get("name") or "爆款工坊").strip()
    created_at = str(draft.get("created_at_cst") or fmt_cst()).strip()
    date_label = created_at[:10] if len(created_at) >= 10 else fmt_cst()[:10]
    subtitle_lead = str(draft.get("subtitle_lead") or "").strip()
    outro_question = str(draft.get("outro_question") or "").strip()

    sections: list[dict[str, str]] = []
    if isinstance(draft.get("sections"), list):
        for idx, sec in enumerate(draft["sections"], 1):
            if not isinstance(sec, dict):
                continue
            sections.append(
                {
                    "index": f"{idx:02d}",
                    "heading": str(sec.get("heading") or f"看点 {idx}").strip(),
                    "body": str(sec.get("body") or "").strip(),
                    "callout": str(sec.get("callout") or "").strip(),
                    "human_slot": str(sec.get("human_slot") or "").strip(),
                }
            )

    sources: list[dict[str, str]] = []
    if isinstance(draft.get("sources"), list):
        for src in draft["sources"]:
            if isinstance(src, dict):
                raw_label = str(src.get("label") or src.get("name") or "").strip()
                clean_label = _strip_local_leaks(raw_label).strip()
                url = str(src.get("url") or "").strip()
                if is_safe_public_url(url):
                    sources.append({"label": clean_label or url, "url": url})
                elif clean_label:
                    sources.append({"label": clean_label, "url": ""})
            elif isinstance(src, str) and src.strip():
                u = src.strip()
                if is_safe_public_url(u):
                    sources.append({"label": u, "url": u})

    return {
        "main_title": _strip_markdown_plain(main_title),
        "alt_titles": [_strip_markdown_plain(t) for t in alt_titles],
        "accent": accent,
        "template_name": _strip_markdown_plain(template_name),
        "date_label": date_label,
        "subtitle_lead": subtitle_lead,
        "sections": [
            {
                **sec,
                "heading": _strip_markdown_plain(sec["heading"]),
            }
            for sec in sections
        ],
        "outro_question": outro_question,
        "sources": sources,
    }


def _render_wechat_html(parts: dict[str, Any]) -> str:
    """Render 100% inline-style WeChat Official Account HTML fragment.

    Guarantees ZERO <style> tags, ZERO <script> tags, and ZERO external links/CDNs.
    """
    accent = parts["accent"]
    accent_tint = _tint_hex(accent, 0.93)
    accent_border = _tint_hex(accent, 0.65)
    accent_dark = _darken_hex(accent, 0.2)

    chunks: list[str] = [
        '<section style="max-width: 677px; margin: 0 auto; padding: 6px 4px; font-family: -apple-system, BlinkMacSystemFont, \'PingFang SC\', \'Hiragino Sans GB\', \'Microsoft YaHei\', sans-serif; color: #222222; background-color: #ffffff; letter-spacing: 0.4px; box-sizing: border-box;">',
        # Header bar
        f'<section style="border-left: 5px solid {accent}; background-color: {accent_tint}; padding: 14px 16px; border-radius: 4px; margin: 0 0 18px 0;">',
        f'<p style="margin: 0 0 6px 0; font-size: 12px; color: {accent_dark}; font-weight: 700; letter-spacing: 1px;">{html.escape(parts["template_name"], quote=True)} · {html.escape(parts["date_label"], quote=True)}</p>',
        f'<h1 style="margin: 0; font-size: 21px; line-height: 1.45; color: #111111; font-weight: 700;">{html.escape(parts["main_title"], quote=True)}</h1>',
        "</section>",
    ]

    # Lead callout box
    lead_paras = _split_paragraphs(parts["subtitle_lead"])
    if lead_paras:
        chunks.append(
            f'<section style="background-color: #f8fafc; border: 1px solid #e2e8f0; border-left: 4px solid {accent}; border-radius: 6px; padding: 14px 16px; margin: 0 0 22px 0;">'
        )
        for idx, para in enumerate(lead_paras):
            mb = "0" if idx == len(lead_paras) - 1 else "10px"
            chunks.append(
                f'<p style="line-height: 1.8; font-size: 15px; color: #334155; margin: 0 0 {mb} 0;">{_inline_md_to_wechat_html(para, accent)}</p>'
            )
        chunks.append("</section>")

    # Numbered sections
    for sec in parts["sections"]:
        chunks.append('<section style="margin: 0 0 24px 0;">')
        chunks.append(
            f'<section style="margin: 0 0 12px 0; padding-bottom: 8px; border-bottom: 1px solid {accent_border};">'
            f'<span style="display: inline-block; background-color: {accent}; color: #ffffff; font-size: 13px; font-weight: 700; padding: 2px 8px; border-radius: 3px; margin-right: 8px; vertical-align: middle;">{html.escape(sec["index"], quote=True)}</span>'
            f'<span style="font-size: 18px; font-weight: 700; color: #111111; line-height: 1.4; vertical-align: middle;">{html.escape(_strip_local_leaks(sec["heading"]), quote=True)}</span>'
            "</section>"
        )

        for para in _split_paragraphs(sec["body"]):
            chunks.append(
                f'<p style="line-height: 1.8; font-size: 16px; color: #222222; margin: 0 0 14px 0;">{_inline_md_to_wechat_html(para, accent)}</p>'
            )

        if sec["callout"]:
            chunks.append(
                f'<section style="background-color: {accent_tint}; border-left: 4px solid {accent}; border-radius: 4px; padding: 12px 14px; margin: 12px 0 14px 0;">'
                f'<p style="margin: 0; font-size: 15px; line-height: 1.75; color: {accent_dark}; font-weight: 600;">{_inline_md_to_wechat_html(sec["callout"], accent)}</p>'
                "</section>"
            )

        if sec["human_slot"]:
            if HUMAN_SLOT_RE.search(sec["human_slot"]):
                chunks.append(
                    '<section style="background-color: #fffbeb; border: 1px dashed #d97706; border-radius: 6px; padding: 12px 14px; margin: 12px 0 14px 0;">'
                    f'<p style="margin: 0; font-size: 15px; line-height: 1.75; color: #92400e;">{_inline_md_to_wechat_html(sec["human_slot"], accent)}</p>'
                    "</section>"
                )
            else:
                chunks.append(
                    '<section style="background-color: #fff7ed; border-left: 4px solid #c2410c; border-radius: 4px; padding: 12px 14px; margin: 12px 0 14px 0;">'
                    '<p style="margin: 0 0 4px 0; font-size: 12px; font-weight: 700; color: #c2410c; letter-spacing: 0.5px;">个人观察</p>'
                    f'<p style="margin: 0; font-size: 15px; line-height: 1.75; color: #431407;">{_inline_md_to_wechat_html(sec["human_slot"], accent)}</p>'
                    "</section>"
                )

        chunks.append("</section>")

    # Outro interaction box
    if parts["outro_question"]:
        chunks.append(
            f'<section style="background-color: {accent_tint}; border: 1px solid {accent_border}; border-radius: 8px; padding: 16px; margin: 22px 0 20px 0;">'
            f'<p style="margin: 0 0 6px 0; font-size: 13px; font-weight: 700; color: {accent_dark};">互动聊聊</p>'
            f'<p style="margin: 0; font-size: 16px; line-height: 1.75; color: #111111; font-weight: 600;">{_inline_md_to_wechat_html(parts["outro_question"], accent)}</p>'
            "</section>"
        )

    # Source list
    if parts["sources"]:
        chunks.append(
            '<section style="border-top: 1px solid #e5e7eb; padding-top: 14px; margin: 20px 0 14px 0;">'
            '<p style="margin: 0 0 8px 0; font-size: 13px; font-weight: 700; color: #4b5563;">参考公开信源</p>'
        )
        for idx, src in enumerate(parts["sources"], 1):
            label_esc = html.escape(src["label"], quote=True)
            url_esc = html.escape(src["url"], quote=True)
            if url_esc:
                chunks.append(
                    f'<p style="margin: 0 0 5px 0; font-size: 12px; line-height: 1.6; color: #6b7280; word-break: break-all;">[{idx}] {label_esc} — {url_esc}</p>'
                )
            else:
                chunks.append(
                    f'<p style="margin: 0 0 5px 0; font-size: 12px; line-height: 1.6; color: #6b7280;">[{idx}] {label_esc}</p>'
                )
        chunks.append("</section>")

    # Compliance disclaimer footer
    chunks.append(
        '<section style="background-color: #f9fafb; border-radius: 4px; padding: 10px 12px; margin: 14px 0 0 0;">'
        f'<p style="margin: 0; font-size: 12px; line-height: 1.6; color: #6b7280;">{html.escape(COMPLIANCE_DISCLAIMER, quote=True)}</p>'
        "</section>"
    )
    chunks.append("</section>")
    return "\n".join(chunks) + "\n"


def _render_toutiao_txt(parts: dict[str, Any]) -> str:
    """Render clean plain text for Toutiao (main title + body + attribution; no alt titles or dividers)."""
    lines: list[str] = []
    lines.append(_strip_markdown_plain(parts["main_title"]))
    lines.append("")

    lead_paras = _split_paragraphs(parts["subtitle_lead"])
    if lead_paras:
        for para in lead_paras:
            lines.append(_strip_markdown_plain(para))
            lines.append("")

    for sec in parts["sections"]:
        lines.append(f"{sec['index']}｜{_strip_markdown_plain(sec['heading'])}")
        lines.append("")
        for para in _split_paragraphs(sec["body"]):
            lines.append(_strip_markdown_plain(para))
            lines.append("")
        if sec["callout"]:
            lines.append(f"「划重点」{_strip_markdown_plain(sec['callout'])}")
            lines.append("")
        if sec["human_slot"]:
            clean_slot = _strip_markdown_plain(sec["human_slot"])
            if HUMAN_SLOT_RE.search(clean_slot):
                lines.append(clean_slot)
            else:
                lines.append(f"【个人观察】{clean_slot}")
            lines.append("")

    if parts["outro_question"]:
        lines.append("【评论区聊聊】")
        lines.append(_strip_markdown_plain(parts["outro_question"]))
        lines.append("")

    if parts["sources"]:
        lines.append("【参考公开信源】")
        for idx, src in enumerate(parts["sources"], 1):
            if src["url"]:
                lines.append(f"[{idx}] {_strip_markdown_plain(src['label'])}：{src['url']}")
            else:
                lines.append(f"[{idx}] {_strip_markdown_plain(src['label'])}")
        lines.append("")

    lines.append(COMPLIANCE_DISCLAIMER)
    return "\n".join(lines).strip() + "\n"


def _render_share_html(parts: dict[str, Any]) -> str:
    """Render standalone single-file offline HTML with noindex/nofollow and light/dark toggle."""
    accent = parts["accent"]
    accent_tint = _tint_hex(accent, 0.92)
    title_esc = html.escape(parts["main_title"], quote=True)
    tpl_esc = html.escape(parts["template_name"], quote=True)
    date_esc = html.escape(parts["date_label"], quote=True)

    lead_html = ""
    lead_paras = _split_paragraphs(parts["subtitle_lead"])
    if lead_paras:
        p_tags = "\n".join(f"<p>{_inline_md_to_share_html(p)}</p>" for p in lead_paras)
        lead_html = f'<section class="lead-box">{p_tags}</section>'

    section_blocks: list[str] = []
    for sec in parts["sections"]:
        body_html = "\n".join(f"<p>{_inline_md_to_share_html(p)}</p>" for p in _split_paragraphs(sec["body"]))
        callout_html = (
            f'<aside class="callout">{_inline_md_to_share_html(sec["callout"])}</aside>'
            if sec["callout"]
            else ""
        )
        human_html = ""
        if sec["human_slot"]:
            if HUMAN_SLOT_RE.search(sec["human_slot"]):
                human_html = f'<aside class="human-slot pending">{_inline_md_to_share_html(sec["human_slot"])}</aside>'
            else:
                human_html = (
                    '<aside class="human-slot filled">'
                    '<div class="slot-label">个人观察</div>'
                    f'<div>{_inline_md_to_share_html(sec["human_slot"])}</div>'
                    "</aside>"
                )
        section_blocks.append(
            f"""<article class="sec-card">
  <h2 class="sec-head"><span class="sec-num">{html.escape(sec["index"], quote=True)}</span><span>{html.escape(_strip_local_leaks(sec["heading"]), quote=True)}</span></h2>
  <div class="sec-body">{body_html}</div>
  {callout_html}
  {human_html}
</article>"""
        )

    outro_html = ""
    if parts["outro_question"]:
        outro_html = (
            '<section class="outro-box">'
            '<div class="outro-label">互动聊聊</div>'
            f'<p>{_inline_md_to_share_html(parts["outro_question"])}</p>'
            "</section>"
        )

    sources_html = ""
    if parts["sources"]:
        li_items: list[str] = []
        for idx, src in enumerate(parts["sources"], 1):
            lbl = html.escape(src["label"], quote=True)
            if src["url"]:
                u = html.escape(src["url"], quote=True)
                li_items.append(
                    f'<li><span class="src-idx">[{idx}]</span> <a href="{u}" target="_blank" rel="noopener noreferrer">{lbl}</a></li>'
                )
            else:
                li_items.append(f'<li><span class="src-idx">[{idx}]</span> {lbl}</li>')
        sources_html = (
            '<section class="sources-box">'
            "<h3>参考公开信源</h3>"
            f'<ul>{"".join(li_items)}</ul>'
            "</section>"
        )

    return f"""<!DOCTYPE html>
<html lang="zh-CN" data-theme="light">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>{title_esc}</title>
<style>
:root {{
  --accent: {accent};
  --accent-soft: {accent_tint};
  --bg: #f6f4ef;
  --surface: #ffffff;
  --ink: #1c1917;
  --ink-muted: #57534e;
  --border: #e7e5e4;
  --shadow: 0 6px 24px rgba(28, 25, 23, 0.06);
}}
[data-theme="dark"] {{
  --bg: #111317;
  --surface: #181c22;
  --ink: #f3f4f6;
  --ink-muted: #9ca3af;
  --border: #2b313c;
  --accent-soft: rgba(15, 118, 110, 0.16);
  --shadow: 0 8px 28px rgba(0, 0, 0, 0.35);
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  padding: 20px 14px 48px;
  background: var(--bg);
  color: var(--ink);
  font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  line-height: 1.75;
  transition: background 0.2s ease, color 0.2s ease;
}}
.page {{
  max-width: 680px;
  margin: 0 auto;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 28px 26px 30px;
  box-shadow: var(--shadow);
}}
.topbar {{
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin-bottom: 16px;
  font-size: 13px;
  color: var(--ink-muted);
}}
.badge {{
  display: inline-block;
  padding: 3px 10px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 700;
}}
.theme-btn {{
  appearance: none;
  border: 1px solid var(--border);
  background: transparent;
  color: var(--ink);
  border-radius: 999px;
  padding: 4px 12px;
  font-size: 12px;
  cursor: pointer;
}}
h1 {{
  margin: 0 0 18px;
  font-size: 25px;
  line-height: 1.38;
  letter-spacing: -0.01em;
}}
.lead-box {{
  background: var(--accent-soft);
  border-left: 4px solid var(--accent);
  border-radius: 8px;
  padding: 14px 16px;
  margin-bottom: 24px;
}}
.lead-box p {{ margin: 0 0 8px; font-size: 15px; }}
.lead-box p:last-child {{ margin-bottom: 0; }}
.sec-card {{ margin-bottom: 26px; }}
.sec-head {{
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 0 0 12px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--border);
  font-size: 19px;
  line-height: 1.4;
}}
.sec-num {{
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 30px;
  height: 24px;
  padding: 0 7px;
  border-radius: 5px;
  background: var(--accent);
  color: #fff;
  font-size: 13px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}}
.sec-body p {{ margin: 0 0 13px; font-size: 16px; }}
.callout {{
  background: var(--accent-soft);
  border-left: 4px solid var(--accent);
  border-radius: 6px;
  padding: 12px 14px;
  margin: 12px 0;
  font-size: 15px;
  font-weight: 600;
}}
.human-slot {{
  border-radius: 8px;
  padding: 12px 14px;
  margin: 12px 0;
  font-size: 15px;
}}
.human-slot.pending {{
  background: rgba(217, 119, 6, 0.1);
  border: 1px dashed #d97706;
  color: #b45309;
}}
.human-slot.filled {{
  background: rgba(194, 65, 12, 0.08);
  border-left: 4px solid #c2410c;
}}
.slot-label {{
  font-size: 12px;
  font-weight: 700;
  color: #c2410c;
  margin-bottom: 4px;
}}
.outro-box {{
  background: var(--accent-soft);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px 18px;
  margin: 24px 0 22px;
}}
.outro-label {{
  font-size: 12px;
  font-weight: 700;
  color: var(--accent);
  margin-bottom: 6px;
}}
.outro-box p {{ margin: 0; font-size: 16px; font-weight: 600; }}
.sources-box {{
  border-top: 1px solid var(--border);
  padding-top: 16px;
  margin-top: 18px;
}}
.sources-box h3 {{ margin: 0 0 10px; font-size: 14px; color: var(--ink-muted); }}
.sources-box ul {{ list-style: none; padding: 0; margin: 0; }}
.sources-box li {{ font-size: 13px; margin-bottom: 6px; word-break: break-all; color: var(--ink-muted); }}
.sources-box a, .sec-body a {{ color: var(--accent); text-decoration: underline; }}
.footer {{
  margin-top: 22px;
  padding-top: 14px;
  border-top: 1px solid var(--border);
  font-size: 12px;
  color: var(--ink-muted);
}}
code {{
  font-family: Consolas, Menlo, monospace;
  font-size: 0.9em;
  padding: 1px 5px;
  border-radius: 4px;
  background: rgba(127, 127, 127, 0.14);
}}
@media (max-width: 600px) {{
  .page {{ padding: 20px 16px; border-radius: 10px; }}
  h1 {{ font-size: 21px; }}
}}
</style>
</head>
<body>
<main class="page">
  <div class="topbar">
    <div><span class="badge">{tpl_esc}</span> <span style="margin-left: 8px;">{date_esc}</span></div>
    <button type="button" class="theme-btn" id="themeToggle">切换深色/浅色</button>
  </div>
  <h1>{title_esc}</h1>
  {lead_html}
  {"".join(section_blocks)}
  {outro_html}
  {sources_html}
  <footer class="footer">{html.escape(COMPLIANCE_DISCLAIMER, quote=True)}</footer>
</main>
<script>
(function() {{
  var root = document.documentElement;
  var btn = document.getElementById("themeToggle");
  function apply(mode) {{
    root.setAttribute("data-theme", mode);
    if (btn) btn.textContent = mode === "dark" ? "浅色阅读" : "深色阅读";
  }}
  var saved = "light";
  try {{ saved = localStorage.getItem("tabloid_share_theme") || "light"; }} catch (e) {{}}
  apply(saved === "dark" ? "dark" : "light");
  if (btn) {{
    btn.addEventListener("click", function() {{
      var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      apply(next);
      try {{ localStorage.setItem("tabloid_share_theme", next); }} catch (e) {{}}
    }});
  }}
}})();
</script>
</body>
</html>
"""


def resolve_draft_template(
    draft: dict[str, Any],
    brief: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Resolve template snapshot for a draft (prefer brief snapshot, fallback to templates dir)."""
    if isinstance(brief, dict) and isinstance(brief.get("template"), dict):
        return brief["template"]
    tpl_id = str(draft.get("template_id") or (brief.get("template_id") if isinstance(brief, dict) else "") or "").strip()
    if tpl_id and is_valid_id(tpl_id):
        try:
            tpl_path = ensure_path_contained(TEMPLATES_DIR, TEMPLATES_DIR / f"{tpl_id}.json")
            loaded_tpl = read_json_file(tpl_path)
            if isinstance(loaded_tpl, dict):
                return loaded_tpl
        except PathContainmentError:
            return None
    return None


def export_draft(
    draft_id: str,
    fmt: str,
    *,
    out_path: Path | None = None,
) -> dict[str, Any]:
    """Deterministically render and atomically write a tabloid draft export (zero network)."""
    if not is_valid_draft_id(draft_id):
        raise ValueError(f"Invalid draft_id: {draft_id!r}")
    norm_fmt = str(fmt or "").strip().lower()
    if norm_fmt not in ALLOWED_EXPORT_FORMATS:
        raise ValueError(
            f"Unsupported export format: {fmt!r} (allowed: {', '.join(sorted(ALLOWED_EXPORT_FORMATS))})"
        )

    draft_dir = ensure_path_contained(DRAFTS_DIR, DRAFTS_DIR / draft_id)
    draft_path = ensure_path_contained(DRAFTS_DIR, draft_dir / "draft.json")
    if not draft_path.is_file():
        raise FileNotFoundError(f"Draft JSON not found for draft_id={draft_id}")

    try:
        draft = read_json_file_strict(draft_path)
    except (json.JSONDecodeError, OSError) as exc:
        raise ValueError(f"Corrupt draft.json for draft_id={draft_id}: {exc}") from exc
    if not isinstance(draft, dict):
        raise ValueError(f"Corrupt draft.json for draft_id={draft_id}")

    brief_path = ensure_path_contained(DRAFTS_DIR, draft_dir / "brief.json")
    brief = read_json_file(brief_path) if brief_path.is_file() else None
    template_obj = resolve_draft_template(draft, brief if isinstance(brief, dict) else None)

    compliance = evaluate_draft_compliance(draft, template_obj, brief=brief if isinstance(brief, dict) else None)
    if compliance["status"] == "BLOCKED":
        raise ComplianceBlockedError(
            "稿件合规校验未通过（BLOCKED），已阻止导出",
            compliance=compliance,
        )

    unfilled_slots = compliance["unfilled_human_slots"]
    parts = _extract_draft_parts(draft, template_obj)

    if norm_fmt == "wechat_html":
        content = _render_wechat_html(parts)
        ext = ".html"
    elif norm_fmt == "toutiao_txt":
        content = _render_toutiao_txt(parts)
        ext = ".txt"
    else:
        content = _render_share_html(parts)
        ext = ".html"

    filename = f"爆款小报_{draft_id}_{norm_fmt}{ext}"
    if out_path is not None:
        target_out = ensure_path_contained(EXPORTS_DIR, Path(out_path))
        filename = target_out.name
    else:
        target_out = ensure_path_contained(EXPORTS_DIR, EXPORTS_DIR / filename)

    write_text_atomic(target_out, content)
    size = target_out.stat().st_size

    return {
        "ok": True,
        "draft_id": draft_id,
        "format": norm_fmt,
        "filename": filename,
        "path": str(target_out),
        "size": size,
        "compliance": compliance,
        "unfilled_human_slots": unfilled_slots,
        "alt_titles": parts["alt_titles"],
        "content": content,
        "download_url": f"/api/tabloid/exports/{urllib.parse.quote(filename)}",
    }


def _cmd_fetch_hot(args: argparse.Namespace) -> int:
    out_path = Path(args.out) if args.out else None
    result = fetch_hot_feeds(out_path=out_path, timeout=args.timeout)
    summary = result["summary"]
    saved_to = result.get("_output_path", "")
    print(
        f"Fetched hot feeds: ok={summary['ok']}, failed={summary['failed']}, "
        f"agy_only={summary['agy_search_only']}, items={summary['items']} -> {saved_to}"
    )
    for src in result["sources"]:
        st = src["status"]
        if st == "ok":
            print(f"  [OK] {src['id']} ({src['mode']}) items={src['count']}")
        elif st == "agy_search_only":
            print(f"  [AGY] {src['id']} ({src['mode']}) {src.get('note', '')}")
        else:
            print(f"  [FAIL] {src['id']} ({src['mode']}) {src.get('error', '')}")
    return 1 if summary["all_failed"] else 0


def _cmd_export(args: argparse.Namespace) -> int:
    out_path = Path(args.out) if args.out else None
    res = export_draft(args.draft, args.format, out_path=out_path)
    comp = res.get("compliance") or {}
    print(
        f"Exported draft={res['draft_id']} format={res['format']} "
        f"compliance={comp.get('status', 'UNKNOWN')} "
        f"size={res['size']} unfilled_human_slots={res['unfilled_human_slots']} -> {res['path']}"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tabloid_ops.py",
        description="Tabloid Studio (爆款工坊) zero-dependency operational CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_fetch = sub.add_parser("fetch-hot", help="Fetch enabled public hot sources concurrently.")
    p_fetch.add_argument(
        "--out",
        type=str,
        default=None,
        help="Optional custom output JSON path strictly inside tabloid/feeds/.",
    )
    p_fetch.add_argument(
        "--timeout",
        type=int,
        default=FETCH_TIMEOUT_SECONDS,
        help=f"Per-source HTTP timeout in seconds (default: {FETCH_TIMEOUT_SECONDS}).",
    )
    p_fetch.set_defaults(func=_cmd_fetch_hot)

    p_exp = sub.add_parser("export", help="Render and export a tabloid draft.")
    p_exp.add_argument("--draft", required=True, help="Draft ID (e.g. drf_20261202_143000_ab12).")
    p_exp.add_argument(
        "--format",
        required=True,
        choices=sorted(ALLOWED_EXPORT_FORMATS),
        help="Target export format.",
    )
    p_exp.add_argument(
        "--out",
        type=str,
        default=None,
        help="Optional custom output file path strictly inside tabloid/exports/.",
    )
    p_exp.set_defaults(func=_cmd_export)

    return parser


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except ComplianceBlockedError as exc:
        reasons = "; ".join(exc.compliance.get("reasons") or [])
        print(f"[ERR] {exc}" + (f" ({reasons})" if reasons else ""), file=sys.stderr)
        return 2
    except PathContainmentError as exc:
        print(f"[ERR] {exc}", file=sys.stderr)
        return 2
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(f"[ERR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
