"""Conservative skill evidence from persisted Codex items; never execute/read paths."""
from pathlib import PurePosixPath
import re


def skill_evidence(item, turn_id=None, created_at=None):
    paths = []
    if item.get('type') == 'commandExecution' and item.get('status') == 'completed' and item.get('exitCode') == 0:
        # A successful shell chain can hide a failed read; do not treat it as proof.
        if re.search(r'[;|\n]', item.get('command', '')):
            return []
        for action in item.get('commandActions', []):
            if action.get('type') == 'read':
                paths.append((action.get('path', ''), 'read'))
    elif item.get('type') == 'userMessage':
        for content in item.get('content', []):
            if content.get('type') == 'skill':
                paths.append((content.get('path', ''), 'loaded'))
    result = {}
    for path, evidence in paths:
        if not isinstance(path, str) or PurePosixPath(path.replace('\\', '/')).name != 'SKILL.md':
            continue
        name = PurePosixPath(path.replace('\\', '/')).parent.name
        if not name:
            continue
        result[path] = {'name': name, 'path': path, 'evidence': evidence,
                        'item_id': item['id'], 'turn_id': turn_id, 'observed_at': created_at}
    return list(result.values())
