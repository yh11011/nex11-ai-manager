"""Record the project instructions and shared tool inventory used by both CLIs."""
from __future__ import annotations

import hashlib
import json
import tomllib
from pathlib import Path


def manifest(cwd: str):
    path = Path(cwd).resolve()
    chain = list(reversed([path, *path.parents]))
    rules = []
    skills = []
    mcp = set()
    for folder in chain:
        agent_file = folder / "AGENTS.md"
        if agent_file.is_file():
            rules.append({"path": str(agent_file), "sha256": hashlib.sha256(agent_file.read_bytes()).hexdigest()})
        skill_root = folder / ".agents" / "skills"
        if skill_root.is_dir():
            for skill in sorted(skill_root.iterdir()):
                entry = skill / "SKILL.md"
                if entry.is_file():
                    skills.append({"name": skill.name, "sha256": hashlib.sha256(entry.read_bytes()).hexdigest()})
        agy_mcp = folder / ".agents" / "mcp_config.json"
        if agy_mcp.is_file():
            try:
                mcp.update(json.loads(agy_mcp.read_text()).get("mcpServers", {}))
            except (ValueError, OSError):
                pass
        codex_mcp = folder / ".codex" / "config.toml"
        if codex_mcp.is_file():
            try:
                mcp.update(tomllib.loads(codex_mcp.read_text()).get("mcp_servers", {}))
            except (ValueError, OSError):
                pass
    global_servers = global_mcp()
    return {"cwd": str(path), "rules": rules, "skills": skills, "project_mcp_names": sorted(mcp),
            "global_mcp_common": sorted(global_servers[0] & global_servers[1]),
            "global_mcp_codex_only": sorted(global_servers[0] - global_servers[1]),
            "global_mcp_agy_only": sorted(global_servers[1] - global_servers[0])}


def global_mcp():
    codex = set()
    agy = set()
    codex_config = Path.home() / ".codex" / "config.toml"
    agy_config = Path.home() / ".gemini" / "config" / "mcp_config.json"
    if codex_config.is_file():
        try:
            codex = {name for name, spec in tomllib.loads(codex_config.read_text()).get("mcp_servers", {}).items()
                     if spec.get("enabled", True)}
        except (ValueError, OSError):
            pass
    if agy_config.is_file() and agy_config.stat().st_size:
        try:
            agy = {name for name, spec in json.loads(agy_config.read_text()).get("mcpServers", {}).items()
                   if not spec.get("disabled", False)}
        except (ValueError, OSError):
            pass
    return codex, agy
