#!/usr/bin/env python3
"""Install, enable, check, or remove the Antigravity Hub Sidecar for AI Manager."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

SIDECAR_ID = "ai-manager-bridge"
REPO_ROOT = Path(__file__).resolve().parent.parent


def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".cfg-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def sidecar_config(repo_root: Path = REPO_ROOT, data_dir: Path | None = None) -> dict:
    venv_py = repo_root / ".venv" / "bin" / "python"
    python_exe = str(venv_py if venv_py.is_file() else Path(sys.executable))
    resolved_data = str((data_dir or (repo_root / "data")).resolve())
    return {
        "display_name": "AI Manager Hub Bridge",
        "description": "Bridges AI Manager plans to native Antigravity Hub project conversations.",
        "command": python_exe,
        "args": [str((repo_root / "hub_bridge.py").resolve())],
        "restart_policy": "always",
        "env": {
            "AI_MANAGER_DATA": resolved_data,
            "PYTHONUNBUFFERED": "1",
        },
    }


def install(gemini_config_dir: Path, repo_root: Path = REPO_ROOT, data_dir: Path | None = None) -> tuple[Path, Path]:
    sidecar_dir = gemini_config_dir / "sidecars" / SIDECAR_ID
    sidecar_file = sidecar_dir / "sidecar.json"
    _atomic_write_json(sidecar_file, sidecar_config(repo_root, data_dir))

    config_file = gemini_config_dir / "config.json"
    cfg: dict = {}
    if config_file.is_file():
        loaded = json.loads(config_file.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            cfg = loaded
    sidecars = cfg.get("sidecars")
    if not isinstance(sidecars, dict):
        sidecars = {}
        cfg["sidecars"] = sidecars
    existing = sidecars.get(SIDECAR_ID) if isinstance(sidecars.get(SIDECAR_ID), dict) else {}
    existing["enabled"] = True
    sidecars[SIDECAR_ID] = existing
    _atomic_write_json(config_file, cfg)
    return sidecar_file, config_file


def uninstall(gemini_config_dir: Path) -> None:
    sidecar_file = gemini_config_dir / "sidecars" / SIDECAR_ID / "sidecar.json"
    sidecar_file.unlink(missing_ok=True)
    config_file = gemini_config_dir / "config.json"
    if config_file.is_file():
        loaded = json.loads(config_file.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            sidecars = loaded.get("sidecars")
            if isinstance(sidecars, dict) and isinstance(sidecars.get(SIDECAR_ID), dict):
                sidecars[SIDECAR_ID]["enabled"] = False
                _atomic_write_json(config_file, loaded)


def check_status(data_dir: Path) -> int:
    sys.path.insert(0, str(REPO_ROOT))
    import hub_bridge

    sock = data_dir / hub_bridge.DEFAULT_SOCKET_NAME
    try:
        info = hub_bridge.request_bridge("GET", "/health", socket_path=sock, timeout=5.0)
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0 if info.get("ok") else 1
    except Exception as exc:
        print(json.dumps({"ok": False, "socket": str(sock), "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage AI Manager Antigravity Hub sidecar")
    parser.add_argument("--config-dir", default=str(Path.home() / ".gemini" / "config"))
    parser.add_argument("--data-dir", default=str(REPO_ROOT / "data"))
    parser.add_argument("--status", action="store_true", help="Probe live hub-bridge.sock health")
    parser.add_argument("--uninstall", action="store_true", help="Disable and remove sidecar.json")
    args = parser.parse_args()

    config_dir = Path(args.config_dir)
    data_dir = Path(args.data_dir)
    if args.status:
        return check_status(data_dir)
    if args.uninstall:
        uninstall(config_dir)
        print(f"Disabled and removed {SIDECAR_ID}")
        return 0

    sidecar_file, config_file = install(config_dir, REPO_ROOT, data_dir)
    print(f"Installed sidecar: {sidecar_file}")
    print(f"Enabled in config: {config_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
