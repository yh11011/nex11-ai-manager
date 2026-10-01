"""Install an already verified Windows CI artifact into the existing VPS service."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import db

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('installer', type=Path)
parser.add_argument('--commit', required=True)
args = parser.parse_args()
import re
if not re.fullmatch(r'[0-9a-f]{40}', args.commit):
    parser.error('Use the full verified Git commit')
content = args.installer.read_bytes()
if content[:2] != b'MZ':
    parser.error('Expected a Windows executable')
root = db.DATA_DIR / 'desktop-release'
root.mkdir(parents=True, exist_ok=True, mode=0o700)
installer = root / 'AI-Manager-Setup.exe'
temporary = installer.with_suffix('.tmp')
temporary.write_bytes(content)
temporary.chmod(0o600)
os.replace(temporary, installer)
metadata = {'commit': args.commit, 'sha256': hashlib.sha256(content).hexdigest(), 'size': len(content)}
temporary = root / 'release.tmp'
temporary.write_text(json.dumps(metadata))
os.replace(temporary, root / 'release.json')
print(json.dumps(metadata))
