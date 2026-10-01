"""Resolve Windows npm Codex shims without running user arguments through cmd.exe."""
import os
import shutil
from pathlib import Path


def resolve(command):
    if os.name != 'nt':
        return command
    executable = shutil.which(command[0])
    if not executable:
        raise RuntimeError(f'找不到 {command[0]}，請完成本機工具安裝並重新啟動桌面程式')
    if Path(executable).suffix.lower() in ('.cmd', '.bat'):
        if command[0] == 'codex':
            entry = Path(executable).parent / 'node_modules' / '@openai' / 'codex' / 'bin' / 'codex.js'
            node = shutil.which('node')
            if entry.is_file() and node:
                return [node, str(entry), *command[1:]]
        raise RuntimeError(f'{command[0]} 是批次檔；請安裝可直接執行的 CLI（Codex 支援標準 npm 安裝）')
    return [executable, *command[1:]]
