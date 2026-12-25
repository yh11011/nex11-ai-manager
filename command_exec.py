"""Safe direct terminal command execution with strict blacklist and anti-bypass checks."""
from __future__ import annotations

import json
import os
import re
import shlex
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import db

MAX_COMMAND_LENGTH = 4000
MAX_TIMEOUT = 120
DEFAULT_TIMEOUT = 30
MAX_OUTPUT_BYTES = 64 * 1024  # 64 KiB per stream

# Binaries always blocked regardless of arguments.
BLOCKED_COMMANDS: dict[str, str] = {
    # Privilege escalation / identity / permissions
    "sudo": "提權程式",
    "su": "切換使用者",
    "doas": "提權程式",
    "pkexec": "提權程式",
    "runuser": "切換使用者",
    "sg": "切換群組",
    "newgrp": "切換群組",
    "setpriv": "權限變更程式",
    "visudo": "sudoers 編輯器",
    "passwd": "密碼修改程式",
    "chpasswd": "密碼修改程式",
    "usermod": "帳號管理程式",
    "useradd": "帳號管理程式",
    "userdel": "帳號管理程式",
    "groupadd": "群組管理程式",
    "groupdel": "群組管理程式",
    "groupmod": "群組管理程式",
    "chown": "檔案擁有者變更",
    "chgrp": "檔案群組變更",
    "chmod": "檔案權限變更",
    "chattr": "檔案屬性變更",
    "setfacl": "ACL 變更",
    "setcap": "capability 變更",
    "mount": "掛載操作",
    "umount": "卸載操作",
    "losetup": "迴路裝置操作",
    "swapon": "交換空間操作",
    "swapoff": "交換空間操作",
    # Destructive file / disk / power / kernel / process operations
    "rm": "刪除檔案",
    "rmdir": "刪除目錄",
    "shred": "銷毀檔案",
    "wipe": "銷毀檔案",
    "srm": "銷毀檔案",
    "unlink": "刪除連結",
    "mv": "移動或覆蓋檔案",
    "ln": "建立連結",
    "truncate": "截斷檔案",
    "tee": "寫入檔案",
    "install": "安裝覆蓋檔案",
    "dd": "低階磁碟寫入",
    "mkfs": "格式化磁碟",
    "mkfs.ext4": "格式化磁碟",
    "mkfs.ext3": "格式化磁碟",
    "mkfs.ext2": "格式化磁碟",
    "mkfs.xfs": "格式化磁碟",
    "mkfs.vfat": "格式化磁碟",
    "mkfs.btrfs": "格式化磁碟",
    "fdisk": "磁碟分割",
    "sfdisk": "磁碟分割",
    "cfdisk": "磁碟分割",
    "parted": "磁碟分割",
    "mkswap": "交換空間格式化",
    "fsck": "檔案系統修復",
    "e2fsck": "檔案系統修復",
    "shutdown": "關機指令",
    "reboot": "重開機指令",
    "poweroff": "關機指令",
    "halt": "停機指令",
    "init": "系統初始化控制",
    "telinit": "系統執行層級控制",
    "systemctl": "系統服務控制",
    "service": "系統服務控制",
    "insmod": "核心模組操作",
    "rmmod": "核心模組操作",
    "modprobe": "核心模組操作",
    "sysctl": "核心參數變更",
    "crontab": "排程操作",
    "at": "排程操作",
    "batch": "排程操作",
    "kill": "終止行程",
    "pkill": "終止行程",
    "killall": "終止行程",
    "killall5": "終止行程",
    "fuser": "終止行程",
    "renice": "調整行程優先權",
    "taskset": "調整行程 CPU 綁定",
    # Package managers
    "apt": "套件管理",
    "apt-get": "套件管理",
    "aptitude": "套件管理",
    "dpkg": "套件管理",
    "snap": "套件管理",
    "dnf": "套件管理",
    "yum": "套件管理",
    "pacman": "套件管理",
    "apk": "套件管理",
    "pip": "套件管理",
    "pip3": "套件管理",
    "brew": "套件管理",
    # Shells & execution wrappers / multiplexers
    "sh": "巢狀 Shell",
    "bash": "巢狀 Shell",
    "dash": "巢狀 Shell",
    "zsh": "巢狀 Shell",
    "ksh": "巢狀 Shell",
    "csh": "巢狀 Shell",
    "tcsh": "巢狀 Shell",
    "fish": "巢狀 Shell",
    "ash": "巢狀 Shell",
    "busybox": "巢狀 Shell/萬用工具",
    "screen": "終端多工器",
    "tmux": "終端多工器",
    "script": "終端錄製/子 Shell",
    "expect": "互動腳本引擎",
    "eval": "動態執行",
    "exec": "取代行程執行",
    "source": "載入腳本",
    ".": "載入腳本",
    "command": "執行包裝器",
    "builtin": "Shell 內建包裝器",
    "xargs": "批次執行包裝器",
    "nohup": "背景執行包裝器",
    "setsid": "獨立會話執行包裝器",
    "timeout": "執行包裝器",
    "strace": "行程追蹤器",
    "ltrace": "函式追蹤器",
    "gdb": "除錯器",
    "lldb": "除錯器",
    "chroot": "容器/根目錄切換",
    "nsenter": "命名空間切換",
    "unshare": "命名空間切換",
    # Containers, infra, firewall, network config
    "docker": "容器操作",
    "podman": "容器操作",
    "kubectl": "叢集操作",
    "helm": "叢集操作",
    "terraform": "基礎設施操作",
    "ansible": "自動化部署",
    "virsh": "虛擬機操作",
    "vagrant": "虛擬機操作",
    "cloudflared": "通道操作",
    "nginx": "反向代理操作",
    "caddy": "反向代理操作",
    "iptables": "防火牆操作",
    "ip6tables": "防火牆操作",
    "nft": "防火牆操作",
    "ufw": "防火牆操作",
    "firewall-cmd": "防火牆操作",
    "tc": "網路流控操作",
    "ip": "網路設定操作",
    "ifconfig": "網路設定操作",
    "route": "路由設定操作",
    "arp": "網路設定操作",
    # Network / exfiltration / remote access
    "curl": "網路傳輸",
    "wget": "網路下載",
    "nc": "網路連線工具",
    "ncat": "網路連線工具",
    "netcat": "網路連線工具",
    "socat": "網路連線工具",
    "telnet": "遠端連線",
    "ssh": "遠端連線",
    "scp": "遠端傳輸",
    "sftp": "遠端傳輸",
    "rsync": "遠端同步",
    "ftp": "檔案傳輸",
    "tftp": "檔案傳輸",
    "dig": "DNS 查詢",
    "nslookup": "DNS 查詢",
    "whois": "網路查詢",
    "nmap": "埠口掃描",
    "masscan": "埠口掃描",
    "tcpdump": "封包擷取",
    "tshark": "封包擷取",
    "wireshark": "封包擷取",
    "lynx": "命令列瀏覽器",
    "w3m": "命令列瀏覽器",
    "aria2c": "網路下載",
    "http": "HTTP 請求工具",
    "https": "HTTP 請求工具",
    "httpie": "HTTP 請求工具",
    # Credential / environment disclosure & cloud CLIs
    "env": "環境變數讀取/包裝",
    "printenv": "環境變數讀取",
    "export": "環境變數變更",
    "set": "環境變數讀取",
    "declare": "環境變數讀取",
    "typeset": "環境變數讀取",
    "compgen": "Shell 內建列舉",
    "gpg": "金鑰工具",
    "openssl": "金鑰/憑證工具",
    "ssh-keygen": "金鑰工具",
    "ssh-add": "金鑰工具",
    "keytool": "金鑰工具",
    "vault": "憑證管理 CLI",
    "op": "憑證管理 CLI",
    "aws": "雲端 CLI",
    "gcloud": "雲端 CLI",
    "az": "雲端 CLI",
    "gh": "GitHub CLI",
    "wrangler": "Cloudflare CLI",
    # Scripting interpreters (except safe version check handled separately)
    "perl": "腳本直譯器",
    "ruby": "腳本直譯器",
    "php": "腳本直譯器",
    "lua": "腳本直譯器",
    "awk": "文字程式直譯器",
    "gawk": "文字程式直譯器",
    "mawk": "文字程式直譯器",
    "nawk": "文字程式直譯器",
    "sed": "文字編輯直譯器",
    "gsed": "文字編輯直譯器",
    "tclsh": "腳本直譯器",
    "wish": "腳本直譯器",
    "rscript": "腳本直譯器",
    "deno": "腳本直譯器",
    "bun": "腳本直譯器",
    "npx": "套件執行器",
    # File archive / patch mutation
    "patch": "檔案修補",
}

# Runtimes allowed ONLY with exact safe read-only version flags.
VERSION_ONLY_COMMANDS = {"python", "python3", "node", "nodejs", "go", "cargo", "npm", "yarn", "pnpm"}
SAFE_VERSION_FLAGS = {"--version", "-V", "-v"}
_PYTHON_VERSION_NAME = re.compile(r"^python\d+(?:\.\d+)*$")

# Git subcommands strictly blocked (destructive, mutating, network, or secret-exposing).
BLOCKED_GIT_SUBCOMMANDS: dict[str, str] = {
    "push": "破壞性或遠端寫入操作",
    "reset": "破壞性歷史重置",
    "clean": "破壞性清除未追蹤檔案",
    "filter-branch": "破壞性歷史重寫",
    "filter-repo": "破壞性歷史重寫",
    "rebase": "歷史改寫",
    "merge": "分支合併",
    "cherry-pick": "提交套用",
    "revert": "提交還原",
    "checkout": "工作樹切換/覆寫",
    "switch": "分支切換",
    "restore": "工作樹覆寫",
    "commit": "建立提交",
    "am": "套用修補",
    "apply": "套用修補",
    "stash": "暫存變更",
    "gc": "儲存庫回收",
    "prune": "儲存庫修剪",
    "repack": "儲存庫重打包",
    "update-ref": "參照覆寫",
    "config": "設定讀寫（可能洩漏憑證或注入命令）",
    "clone": "遠端複製",
    "fetch": "遠端抓取",
    "pull": "遠端拉取",
    "submodule": "子模組操作",
    "worktree": "工作樹操作",
    "daemon": "Git 網路服務",
    "http-backend": "Git HTTP 服務",
    "instaweb": "Git Web 服務",
    "send-email": "寄送郵件",
    "credential": "憑證操作",
    "hook": "Hook 操作",
    "archive": "匯出封存",
    "bundle": "匯出封裝",
    "replace": "參照取代",
    "symbolic-ref": "參照覆寫",
    "fast-import": "批量匯入",
    "fast-export": "批量匯出",
    "update-index": "索引寫入",
    "commit-tree": "底層寫入",
    "write-tree": "底層寫入",
    "read-tree": "底層寫入",
    "mktree": "底層寫入",
    "hash-object": "底層寫入",
    "notes": "註記寫入",
    "format-patch": "建立修補檔",
}

BLOCKED_GIT_GLOBAL_FLAGS = {
    "-c", "--exec-path", "--config-env", "--upload-pack", "--receive-pack",
}

BLOCKED_FIND_FLAGS = {
    "-exec", "-execdir", "-ok", "-okdir", "-delete", "-fls", "-fprint", "-fprint0", "-fprintf",
}

# Control characters and Unicode bidi/zero-width spoofing characters.
_DANGEROUS_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")

# Sensitive file names and path fragments.
_SENSITIVE_FILENAMES = {
    ".env",
    "id_rsa",
    "id_ed25519",
    "id_dsa",
    "id_ecdsa",
    "authorized_keys",
    "known_hosts",
    "credentials.json",
    "secrets.json",
    "hosts.yml",
    "local.properties",
    "google-services.json",
    "vapid.json",
    "tasks.sqlite3",
    ".npmrc",
    ".pypirc",
    ".netrc",
    ".git-credentials",
    "cert.pem",
}
_SENSITIVE_SUFFIXES = (
    ".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".db", ".sqlite", ".sqlite3",
)
_SENSITIVE_DIR_PARTS = {
    ".ssh", ".gnupg", ".aws", ".kube", ".cloudflared", ".codex", ".gemini", ".docker",
}
_SENSITIVE_PATH_PREFIXES = (
    "/proc/", "/dev/", "/etc/shadow", "/etc/gshadow", "/etc/sudoers",
    "/etc/passwd", "/etc/ssh", "/root/", "/root",
)
_ENV_FILE_RE = re.compile(r"^\.env(?:\..+)?$", re.IGNORECASE)
_ALLOWED_ENV_EXAMPLES = {".env.example", ".env.sample", ".env.template"}
_CF_CRED_JSON_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.json$",
    re.IGNORECASE,
)

# Output and audit redaction patterns.
_REDACT_PATTERNS = (
    re.compile(
        r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|$)"
    ),
    re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._\-]{20,}"),
    re.compile(
        r"(?i)\b([A-Z0-9_]*(?:SECRET|PASSWORD|PASSWD|API_KEY|ACCESS_TOKEN|AUTH_TOKEN|PRIVATE_KEY|JWT_SECRET_KEY|TOKEN)[A-Z0-9_]*)\s*=\s*(['\"]?)([^\s'\"]{8,})\2"
    ),
)

_SAFE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


def _block(rule: str, reason: str) -> dict[str, Any]:
    return {"allowed": False, "blocked_rule": rule, "blocked_reason": reason}


def redact_secrets(text: str) -> str:
    if not text:
        return text
    out = text
    for idx, pattern in enumerate(_REDACT_PATTERNS):
        if idx == 8:
            out = pattern.sub(r"\1[REDACTED]", out)
        elif idx == 9:
            out = pattern.sub(r"\1=\2[REDACTED]\2", out)
        else:
            out = pattern.sub("[REDACTED]", out)
    return out


def allowed_roots() -> list[Path]:
    env_roots = os.environ.get("AI_MANAGER_TERMINAL_ROOTS", "").strip()
    if env_roots:
        roots = [Path(p).resolve() for p in env_roots.split(os.pathsep) if p.strip()]
        if roots:
            return roots
    default_root = Path(
        os.environ.get("AI_MANAGER_PROJECT_ROOT", Path(__file__).resolve().parent.parent)
    ).resolve()
    return [default_root]


def _load_custom_blacklist() -> dict[str, Any]:
    """Load additive custom blacklist rules from DATA_DIR/terminal_blacklist.json.

    Built-in rules can never be disabled by this file.
    """
    path = db.DATA_DIR / "terminal_blacklist.json"
    if not path.is_file():
        return {"blocked_commands": [], "blocked_patterns": [], "blocked_paths": []}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"blocked_commands": [], "blocked_patterns": [], "blocked_paths": []}
    if not isinstance(raw, dict):
        return {"blocked_commands": [], "blocked_patterns": [], "blocked_paths": []}
    cmds = [str(c).strip().lower() for c in raw.get("blocked_commands", []) if isinstance(c, str) and c.strip()]
    pats = [str(p) for p in raw.get("blocked_patterns", []) if isinstance(p, str) and p]
    paths = [str(p).strip() for p in raw.get("blocked_paths", []) if isinstance(p, str) and p.strip()]
    return {"blocked_commands": cmds, "blocked_patterns": pats, "blocked_paths": paths}


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def validate_cwd(raw_cwd: str | None) -> tuple[Path | None, str | None, str | None]:
    """Validate cwd against directory boundary and data-dir protection.

    Returns (resolved_path, blocked_rule, blocked_reason).
    """
    roots = allowed_roots()
    if not raw_cwd:
        target = roots[0]
        if not target.is_dir():
            return None, "cwd_missing", f"預設工作目錄不存在：{target}"
        return target, None, None

    if "\x00" in raw_cwd or "\n" in raw_cwd or "\r" in raw_cwd:
        return None, "cwd_boundary", "工作目錄包含非法控制字元"

    candidate = Path(raw_cwd)
    if ".." in candidate.parts:
        return None, "cwd_boundary", f"拒絕路徑穿越（..）：{raw_cwd}"

    if not candidate.is_absolute():
        candidate = roots[0] / candidate

    try:
        resolved = candidate.resolve(strict=False)
    except (OSError, RuntimeError):
        return None, "cwd_boundary", f"無法解析工作目錄：{raw_cwd}"

    data_dir = db.DATA_DIR.resolve()
    if _is_within(resolved, data_dir):
        return None, "cwd_boundary", "禁止在 AI Manager 內部資料目錄中執行命令"

    if not any(_is_within(resolved, root) for root in roots):
        return None, "cwd_boundary", f"工作目錄超出允許範圍：{resolved}"

    if not resolved.exists() or not resolved.is_dir():
        return None, "cwd_missing", f"工作目錄不存在：{resolved}"

    return resolved, None, None


def _scan_shell_syntax(command: str) -> dict[str, Any] | None:
    """Layer 1: Reject shell chaining, redirection, substitution, and control chars."""
    if not command or not command.strip():
        return _block("empty_command", "命令不可為空白")
    if len(command) > MAX_COMMAND_LENGTH:
        return _block("command_too_long", f"命令長度超過上限（{MAX_COMMAND_LENGTH} 字元）")
    if "\r" in command or "\n" in command:
        return _block("multiline_command", "禁止多行命令或換行字元串接")
    if _DANGEROUS_CHARS_RE.search(command):
        return _block("control_char", "命令包含非法控制或隱藏字元")

    in_single = False
    in_double = False
    i = 0
    length = len(command)
    while i < length:
        ch = command[i]
        if in_single:
            if ch == "'":
                in_single = False
            i += 1
            continue
        if ch == "\\" and i + 1 < length:
            nxt = command[i + 1]
            # Block backslash escaping of newlines or metacharacters outside quotes
            if nxt in ("\n", "\r"):
                return _block("multiline_command", "禁止反斜線換行串接")
            i += 2
            continue
        if in_double:
            if ch == '"':
                in_double = False
            elif ch == "`":
                return _block("shell_substitution", "禁止反引號命令替換")
            elif ch == "$" and i + 1 < length and command[i + 1] in ("(", "{"):
                return _block("shell_substitution", "禁止命令替換或變數展開（$() / ${}）")
            i += 1
            continue

        # Unquoted context
        if ch == "'":
            in_single = True
        elif ch == '"':
            in_double = True
        elif ch == "`":
            return _block("shell_substitution", "禁止反引號命令替換")
        elif ch == "$" and i + 1 < length and command[i + 1] in ("(", "{"):
            return _block("shell_substitution", "禁止命令替換或變數展開（$() / ${}）")
        elif ch in (";", "|", "&", ">", "<"):
            op = ch
            if i + 1 < length and command[i + 1] == ch:
                op = ch + ch
            return _block("shell_operator", f"禁止 Shell 串接、管線或重導向運算子（{op}）")
        elif ch in ("(", ")", "{", "}"):
            return _block("shell_operator", f"禁止子 Shell 或指令群組語法（{ch}）")
        i += 1

    if in_single or in_double:
        return _block("parse_error", "命令引號未正確閉合")
    return None


def _is_sensitive_name(name: str) -> str | None:
    lower = name.lower()
    if lower in _SENSITIVE_FILENAMES:
        return f"敏感憑證檔 {name}"
    if _ENV_FILE_RE.match(lower) and lower not in _ALLOWED_ENV_EXAMPLES:
        return f"環境設定檔 {name}"
    if lower.endswith(_SENSITIVE_SUFFIXES):
        return f"金鑰/資料庫敏感副檔名 {name}"
    if _CF_CRED_JSON_RE.match(lower):
        return f"疑似 Cloudflare 憑證檔 {name}"
    return None


def _check_sensitive_path(raw_arg: str, cwd: Path, custom_paths: list[str]) -> dict[str, Any] | None:
    """Layer 4: Block access to sensitive credentials, system files, DATA_DIR, and symlinks to them."""
    if not raw_arg:
        return None

    # Handle git ref:path syntax like HEAD:.env
    check_candidates = [raw_arg]
    if ":" in raw_arg and not raw_arg.startswith("/"):
        _, _, after_colon = raw_arg.partition(":")
        if after_colon:
            check_candidates.append(after_colon)
    # Handle --flag=value syntax
    if raw_arg.startswith("-") and "=" in raw_arg:
        _, _, value = raw_arg.partition("=")
        if value:
            check_candidates.append(value)

    data_dir = db.DATA_DIR.resolve()
    resolved_custom = [Path(p).resolve(strict=False) for p in custom_paths]

    for item in check_candidates:
        if item.startswith("-") and not item.startswith(("./", "../", "/")):
            continue
        cleaned = item.strip()
        if not cleaned:
            continue
        normalized_slashes = re.sub(r"/+", "/", cleaned)
        for prefix in _SENSITIVE_PATH_PREFIXES:
            if normalized_slashes == prefix.rstrip("/") or normalized_slashes.startswith(prefix):
                return _block("sensitive_path", f"禁止存取敏感系統路徑：{cleaned}")

        parts = Path(normalized_slashes).parts
        if any(part.lower() in _SENSITIVE_DIR_PARTS for part in parts):
            return _block("sensitive_file", f"禁止存取敏感憑證目錄：{cleaned}")

        basename = Path(normalized_slashes).name
        if basename:
            hit = _is_sensitive_name(basename)
            if hit:
                return _block("sensitive_file", f"禁止存取{hit}")

        # Resolve path (including symlink target) relative to cwd
        try:
            candidate = Path(cleaned)
            full = candidate if candidate.is_absolute() else (cwd / candidate)
            if full.exists() or full.is_symlink():
                real = full.resolve(strict=False)
                real_str = str(real)
                for prefix in _SENSITIVE_PATH_PREFIXES:
                    if real_str == prefix.rstrip("/") or real_str.startswith(prefix):
                        return _block("sensitive_path", f"禁止透過連結或路徑存取敏感系統路徑：{cleaned} -> {real_str}")
                if _is_within(real, data_dir):
                    return _block("sensitive_file", f"禁止存取 AI Manager 內部資料目錄：{cleaned}")
                if any(part.lower() in _SENSITIVE_DIR_PARTS for part in real.parts):
                    return _block("sensitive_file", f"禁止透過連結存取敏感憑證目錄：{cleaned}")
                real_hit = _is_sensitive_name(real.name)
                if real_hit:
                    return _block("sensitive_file", f"禁止透過連結或路徑存取{real_hit}")
                for custom_p in resolved_custom:
                    if _is_within(real, custom_p):
                        return _block("custom_blacklist_path", f"命中自訂禁止存取路徑：{cleaned}")
            else:
                for custom_p in resolved_custom:
                    if normalized_slashes == str(custom_p) or normalized_slashes.startswith(str(custom_p) + "/"):
                        return _block("custom_blacklist_path", f"命中自訂禁止存取路徑：{cleaned}")
        except (OSError, RuntimeError):
            continue
    return None


def _check_git(argv: list[str], cwd: Path) -> dict[str, Any] | None:
    """Layer 3: Inspect git global flags and subcommands."""
    idx = 1
    roots = allowed_roots()
    while idx < len(argv):
        tok = argv[idx]
        if tok == "--":
            idx += 1
            break
        if tok in BLOCKED_GIT_GLOBAL_FLAGS or any(tok.startswith(f + "=") for f in BLOCKED_GIT_GLOBAL_FLAGS):
            return _block("git_dangerous_flag", f"禁止高危 Git 全域參數（{tok}）")
        if tok == "-C":
            if idx + 1 >= len(argv):
                return _block("parse_error", "git -C 缺少目標目錄")
            target_dir = argv[idx + 1]
            candidate = Path(target_dir)
            if ".." in candidate.parts:
                return _block("cwd_boundary", f"git -C 拒絕路徑穿越：{target_dir}")
            resolved = (candidate if candidate.is_absolute() else (cwd / candidate)).resolve(strict=False)
            if not any(_is_within(resolved, r) for r in roots):
                return _block("cwd_boundary", f"git -C 目標目錄超出允許範圍：{target_dir}")
            idx += 2
            continue
        if tok.startswith("-C") and len(tok) > 2:
            target_dir = tok[2:]
            candidate = Path(target_dir)
            if ".." in candidate.parts:
                return _block("cwd_boundary", f"git -C 拒絕路徑穿越：{target_dir}")
            resolved = (candidate if candidate.is_absolute() else (cwd / candidate)).resolve(strict=False)
            if not any(_is_within(resolved, r) for r in roots):
                return _block("cwd_boundary", f"git -C 目標目錄超出允許範圍：{target_dir}")
            idx += 1
            continue
        if tok in ("--git-dir", "--work-tree"):
            if idx + 1 >= len(argv):
                return _block("parse_error", f"git {tok} 缺少路徑")
            target_dir = argv[idx + 1]
            resolved = (Path(target_dir) if Path(target_dir).is_absolute() else (cwd / target_dir)).resolve(strict=False)
            if not any(_is_within(resolved, r) for r in roots):
                return _block("cwd_boundary", f"git {tok} 路徑超出允許範圍：{target_dir}")
            idx += 2
            continue
        if tok.startswith(("--git-dir=", "--work-tree=")):
            _, _, target_dir = tok.partition("=")
            resolved = (Path(target_dir) if Path(target_dir).is_absolute() else (cwd / target_dir)).resolve(strict=False)
            if not any(_is_within(resolved, r) for r in roots):
                return _block("cwd_boundary", f"git 路徑參數超出允許範圍：{target_dir}")
            idx += 1
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        # First non-option token is the git subcommand
        subcmd = tok.lower()
        rest = argv[idx + 1:]
        if subcmd in BLOCKED_GIT_SUBCOMMANDS:
            if subcmd == "push":
                if any(a in ("-f", "--force", "--force-with-lease", "--force-if-includes") or a.startswith("+") for a in rest):
                    return _block("git_destructive", f"禁止強制推送（git push）：{BLOCKED_GIT_SUBCOMMANDS[subcmd]}")
            return _block("git_destructive", f"禁止執行 git {subcmd}（{BLOCKED_GIT_SUBCOMMANDS[subcmd]}）")
        if subcmd == "branch":
            if any(a in ("-d", "-D", "-m", "-M", "-c", "-C", "-f", "--delete", "--move", "--force", "--copy", "--set-upstream-to", "--unset-upstream") for a in rest):
                return _block("git_destructive", "禁止修改或刪除 Git 分支")
        if subcmd == "tag":
            if any(a in ("-d", "-f", "-a", "-s", "-u", "--delete", "--force", "--annotate", "--sign") for a in rest):
                return _block("git_destructive", "禁止建立、修改或刪除 Git 標籤")
            # `git tag <name>` without -l/--list creates a tag
            if not any(a in ("-l", "--list", "-v", "--verify", "--contains", "--no-contains", "--merged", "--no-merged") for a in rest) and any(not a.startswith("-") for a in rest):
                return _block("git_destructive", "禁止建立 Git 標籤，僅允許唯讀查詢")
        if subcmd == "remote":
            if any(a.lower() in ("add", "set-url", "remove", "rm", "rename", "prune", "set-head", "set-branches", "update") for a in rest):
                return _block("git_destructive", "禁止修改 Git remote 設定")
            if any(a in ("-v", "--verbose") for a in rest):
                return _block("sensitive_path", "禁止顯示 Git remote URL（可能包含憑證）")
        if subcmd == "reflog":
            if any(a.lower() in ("expire", "delete") for a in rest):
                return _block("git_destructive", "禁止刪除或過期 Git reflog")
        return None
    return None


def _check_find(argv: list[str], cwd: Path) -> dict[str, Any] | None:
    roots = allowed_roots()
    for arg in argv[1:]:
        if arg in BLOCKED_FIND_FLAGS:
            return _block("find_dangerous_flag", f"禁止 find 執行/刪除參數（{arg}）")
        if arg.startswith("-"):
            break
        candidate = Path(arg)
        if ".." in candidate.parts:
            return _block("cwd_boundary", f"find 拒絕路徑穿越：{arg}")
        resolved = (candidate if candidate.is_absolute() else (cwd / candidate)).resolve(strict=False)
        if not any(_is_within(resolved, r) for r in roots):
            return _block("cwd_boundary", f"find 搜尋路徑超出允許範圍：{arg}")
    return None


def check_command(command: str, cwd: Path) -> tuple[list[str] | None, dict[str, Any]]:
    """Run all 5 safety layers on command. Returns (argv, verdict)."""
    # Layer 1: Raw input & shell syntax checks
    syntax_block = _scan_shell_syntax(command)
    if syntax_block:
        return None, syntax_block

    # Layer 5 pre-load (additive custom rules; built-ins cannot be disabled)
    custom = _load_custom_blacklist()

    # Check raw command against custom regex patterns
    for pat in custom["blocked_patterns"]:
        try:
            if re.search(pat, command, re.IGNORECASE):
                return None, _block("custom_blacklist_pattern", f"命中自訂黑名單規則：{pat}")
        except re.error:
            if pat.lower() in command.lower():
                return None, _block("custom_blacklist_pattern", f"命中自訂黑名單關鍵字：{pat}")

    # Detect backslash obfuscation in the first raw token (e.g. r\m, s\udo)
    stripped = command.lstrip()
    raw_first = stripped.split(None, 1)[0] if stripped else ""
    if "\\" in raw_first:
        return None, _block("obfuscated_command", "禁止使用反斜線混淆命令名稱")

    try:
        argv = shlex.split(command, comments=False, posix=True)
    except ValueError as exc:
        return None, _block("parse_error", f"命令解析失敗：{exc}")
    if not argv:
        return None, _block("empty_command", "命令不可為空白")

    # Layer 2: Normalized binary blacklist
    raw_bin = argv[0]
    if "=" in raw_bin and not raw_bin.startswith("/"):
        return None, _block("env_override", "禁止在命令前覆寫環境變數")

    cmd_name = os.path.basename(raw_bin).lower()
    if cmd_name in BLOCKED_COMMANDS:
        return None, _block("blocked_command", f"禁止執行高危命令 {cmd_name}（{BLOCKED_COMMANDS[cmd_name]}）")
    if cmd_name in custom["blocked_commands"]:
        return None, _block("custom_blacklist_command", f"命中自訂黑名單命令：{cmd_name}")

    # Check version-only scripting runtimes (e.g. python3 --version is allowed; python3 -c is blocked)
    if cmd_name in VERSION_ONLY_COMMANDS or _PYTHON_VERSION_NAME.match(cmd_name):
        if len(argv) == 2 and argv[1] in SAFE_VERSION_FLAGS:
            return argv, {"allowed": True, "blocked_rule": None, "blocked_reason": None}
        return None, _block(
            "blocked_command",
            f"直譯器/執行器 {cmd_name} 僅允許查詢版本（--version / -V / -v）",
        )

    # Layer 3: Command-specific argument rules
    if cmd_name == "git":
        git_block = _check_git(argv, cwd)
        if git_block:
            return None, git_block
    elif cmd_name == "find":
        find_block = _check_find(argv, cwd)
        if find_block:
            return None, find_block

    # Layer 4: Sensitive files, credential paths, DATA_DIR, and symlink target protection
    for arg in argv[1:]:
        sens_block = _check_sensitive_path(arg, cwd, custom["blocked_paths"])
        if sens_block:
            return None, sens_block

    return argv, {"allowed": True, "blocked_rule": None, "blocked_reason": None}


def _safe_env(cwd: Path) -> dict[str, str]:
    """Construct a minimal, secret-free environment for subprocess execution."""
    return {
        "PATH": _SAFE_PATH,
        "HOME": str(cwd),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TERM": "dumb",
        "TZ": os.environ.get("TZ", "UTC"),
        "NO_COLOR": "1",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_PAGER": "cat",
        "PAGER": "cat",
    }


def _read_stream_capped(stream, limit: int, out_buf: bytearray, truncated_flag: list[bool]) -> None:
    try:
        while True:
            chunk = stream.read(4096)
            if not chunk:
                break
            remaining = limit - len(out_buf)
            if remaining > 0:
                out_buf.extend(chunk[:remaining])
            if len(chunk) > remaining:
                truncated_flag[0] = True
    finally:
        try:
            stream.close()
        except OSError:
            pass


def execute_command(
    command: str,
    cwd: str | None = None,
    timeout: int = DEFAULT_TIMEOUT,
    actor: str = "user",
) -> dict[str, Any]:
    """Validate, execute (without shell), redact, and audit a single terminal command."""
    started = time.monotonic()
    bounded_timeout = max(1, min(int(timeout or DEFAULT_TIMEOUT), MAX_TIMEOUT))
    redacted_cmd = redact_secrets((command or "")[:MAX_COMMAND_LENGTH])

    resolved_cwd, cwd_rule, cwd_reason = validate_cwd(cwd)
    if resolved_cwd is None:
        duration_ms = int((time.monotonic() - started) * 1000)
        audit_id = db.record_terminal_audit(
            actor=actor,
            command=redacted_cmd,
            cwd=(cwd or "")[:1000],
            allowed=False,
            blocked_reason=cwd_reason,
            blocked_rule=cwd_rule,
            duration_ms=duration_ms,
        )
        return {
            "ok": False,
            "blocked": True,
            "blocked_rule": cwd_rule,
            "blocked_reason": cwd_reason,
            "command": redacted_cmd,
            "cwd": cwd or "",
            "stdout": "",
            "stderr": "",
            "exit_code": None,
            "timed_out": False,
            "truncated": False,
            "duration_ms": duration_ms,
            "audit_id": audit_id,
        }

    argv, verdict = check_command(command, resolved_cwd)
    if not verdict["allowed"] or argv is None:
        duration_ms = int((time.monotonic() - started) * 1000)
        audit_id = db.record_terminal_audit(
            actor=actor,
            command=redacted_cmd,
            cwd=str(resolved_cwd),
            allowed=False,
            blocked_reason=verdict["blocked_reason"],
            blocked_rule=verdict["blocked_rule"],
            duration_ms=duration_ms,
        )
        return {
            "ok": False,
            "blocked": True,
            "blocked_rule": verdict["blocked_rule"],
            "blocked_reason": verdict["blocked_reason"],
            "command": redacted_cmd,
            "cwd": str(resolved_cwd),
            "stdout": "",
            "stderr": "",
            "exit_code": None,
            "timed_out": False,
            "truncated": False,
            "duration_ms": duration_ms,
            "audit_id": audit_id,
        }

    stdout_buf = bytearray()
    stderr_buf = bytearray()
    stdout_trunc = [False]
    stderr_trunc = [False]
    timed_out = False
    exit_code: int | None = None

    try:
        proc = subprocess.Popen(
            argv,
            shell=False,
            cwd=str(resolved_cwd),
            env=_safe_env(resolved_cwd),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            close_fds=True,
        )
        t_out = threading.Thread(
            target=_read_stream_capped,
            args=(proc.stdout, MAX_OUTPUT_BYTES, stdout_buf, stdout_trunc),
            daemon=True,
        )
        t_err = threading.Thread(
            target=_read_stream_capped,
            args=(proc.stderr, MAX_OUTPUT_BYTES, stderr_buf, stderr_trunc),
            daemon=True,
        )
        t_out.start()
        t_err.start()
        try:
            exit_code = proc.wait(timeout=bounded_timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            exit_code = 124
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        t_out.join(timeout=2)
        t_err.join(timeout=2)
    except FileNotFoundError:
        exit_code = 127
        stderr_buf.extend(f"找不到命令：{argv[0]}\n".encode("utf-8"))
    except PermissionError:
        exit_code = 126
        stderr_buf.extend(f"沒有權限執行：{argv[0]}\n".encode("utf-8"))
    except OSError as exc:
        exit_code = 126
        stderr_buf.extend(f"執行失敗：{exc}\n".encode("utf-8"))

    stdout_text = redact_secrets(bytes(stdout_buf).decode("utf-8", errors="replace"))
    stderr_text = redact_secrets(bytes(stderr_buf).decode("utf-8", errors="replace"))
    truncated = stdout_trunc[0] or stderr_trunc[0]
    duration_ms = int((time.monotonic() - started) * 1000)

    audit_id = db.record_terminal_audit(
        actor=actor,
        command=redacted_cmd,
        cwd=str(resolved_cwd),
        allowed=True,
        blocked_reason=None,
        blocked_rule=None,
        exit_code=exit_code,
        timed_out=timed_out,
        truncated=truncated,
        duration_ms=duration_ms,
        stdout_bytes=len(stdout_buf),
        stderr_bytes=len(stderr_buf),
    )
    return {
        "ok": (exit_code == 0 and not timed_out),
        "blocked": False,
        "blocked_rule": None,
        "blocked_reason": None,
        "command": redacted_cmd,
        "cwd": str(resolved_cwd),
        "stdout": stdout_text,
        "stderr": stderr_text,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "truncated": truncated,
        "duration_ms": duration_ms,
        "audit_id": audit_id,
    }
