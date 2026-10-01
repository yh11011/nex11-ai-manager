"""Bounded tool probes and a generated Markdown inventory, without credentials."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path

TOOLS = {
    'git': ('--version', '原始碼與 GitHub 版本同步'),
    'gh': ('--version', 'GitHub 專案、登入與交付'),
    'codex': ('--version', 'AI 任務執行；使用既有 CLI 登入'),
    'agy': ('--version', 'Antigravity AI 任務執行'),
    'java': ('-version', 'Android／JVM 建置'),
    'adb': ('version', 'Android 裝置操作'),
    'sdkmanager': ('--version', 'Android SDK 套件'),
    'gradle': ('--version', 'Gradle 建置；專案也可使用 Gradle Wrapper'),
    'node': ('--version', 'JavaScript 工具'),
    'python': ('--version', 'Python 工具'),
    'dotnet': ('--version', '.NET 建置'),
}


def locate(name):
    executable = shutil.which(name)
    if not executable:
        roots = [os.environ.get('ANDROID_HOME'), os.environ.get('ANDROID_SDK_ROOT')]
        if os.name == 'nt':
            roots.append(str(Path.home() / 'AppData' / 'Local' / 'Android' / 'Sdk'))
        for root in roots:
            candidates = ([Path(root) / 'platform-tools' / 'adb.exe', Path(root) / 'platform-tools' / 'adb'] if name == 'adb' and root else
                          [Path(root) / 'cmdline-tools' / 'latest' / 'bin' / 'sdkmanager.bat', Path(root) / 'cmdline-tools' / 'latest' / 'bin' / 'sdkmanager'] if name == 'sdkmanager' and root else [])
            executable = next((str(p) for p in candidates if p.is_file()), None)
            if executable:
                break
    return executable


def probe(name, argument):
    executable = locate(name)
    if not executable:
        return '未找到', '—'
    try:
        from cli_paths import resolve
        command = resolve([name, argument]) if name == 'codex' else [executable, argument]
        result = subprocess.run(command, capture_output=True, text=True,
                                timeout=12, errors='replace', **({'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}))
        # Only capture a version marker, never arbitrary command diagnostics.
        import re
        match = re.search(r'\b\d+(?:\.\d+){0,3}(?:[-+][\w.]+)?', result.stdout + result.stderr)
        return ('已驗證' if result.returncode == 0 else '已安裝，檢查未通過'), match.group(0) if match else '版本未辨識'
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        return '已安裝，檢查未通過', '版本未辨識'


def generate(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    notes = root / 'TOOLS.notes.md'
    try:
        with notes.open('x', encoding='utf-8') as initial:
            initial.write('# 人工補充\n\n可記錄特殊工具的用途與操作方式；請勿填入密碼或 token。\n')
    except FileExistsError:
        pass
    lines = ['# 工具清單', '', f'系統：{platform.system()} {platform.machine()}', '',
             '下表由程式偵測；「已驗證」僅代表版本命令成功，帳號與專案設定須在使用前檢查。', '',
             '| 工具 | 狀態 | 版本 | 執行入口 | 用途 |', '| --- | --- | --- | --- | --- |']
    for name, (argument, purpose) in TOOLS.items():
        state, version = probe(name, argument)
        entry = (locate(name) or '—').replace('|', '&#124;').replace('`', '')
        lines.append(f'| {name} | {state} | {version} | `{entry}` | {purpose} |')
    # Notes are intentionally user authored, rather than scraped config files.
    lines += ['', '## 人工補充（尚未自動驗證）', '', notes.read_text(encoding='utf-8')[:60000]]
    markdown = '\n'.join(lines)
    import tempfile
    fd, name = tempfile.mkstemp(prefix='TOOLS-', suffix='.tmp', dir=root)
    temporary = Path(name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(markdown)
        temporary.replace(root / 'TOOLS.md')
    finally:
        temporary.unlink(missing_ok=True)
    return markdown
