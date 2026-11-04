"""Install an already verified Android APK artifact into the existing VPS service."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import db


def publish(apk_path: Path, commit: str, version_name: str = '1.0.0'):
    if not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('Use the full verified Git commit')
    content = apk_path.read_bytes()
    if content[:4] != b'PK\x03\x04':
        raise ValueError('Expected an Android APK package')
    root = db.DATA_DIR / 'mobile-release'
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = root / 'AI-Manager.apk'
    temporary = target.with_suffix('.tmp')
    temporary.write_bytes(content)
    temporary.chmod(0o600)
    os.replace(temporary, target)
    metadata = {
        'commit': commit,
        'sha256': hashlib.sha256(content).hexdigest(),
        'size': len(content),
        'version_name': version_name,
        'updated_at': db.now(),
    }
    temporary_meta = root / 'release.tmp'
    temporary_meta.write_text(json.dumps(metadata), encoding='utf-8')
    os.replace(temporary_meta, root / 'release.json')
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('apk', type=Path)
    parser.add_argument('--commit', required=True)
    parser.add_argument('--version', default='1.0.0')
    args = parser.parse_args()
    try:
        metadata = publish(args.apk, args.commit, args.version)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(metadata))


if __name__ == '__main__':
    main()
