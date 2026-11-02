import unittest
from conversation_skills import skill_evidence


class SkillEvidenceTests(unittest.TestCase):
    def test_successful_read_and_explicit_load(self):
        item = {'id': 'read-a', 'type': 'commandExecution', 'status': 'completed', 'exitCode': 0,
                'commandActions': [{'type': 'read', 'path': '/skills/demo/SKILL.md'}]}
        result = skill_evidence(item, 'turn-a', 123)
        self.assertEqual(result, [{'name': 'demo', 'path': '/skills/demo/SKILL.md', 'evidence': 'read',
                                  'item_id': 'read-a', 'turn_id': 'turn-a', 'observed_at': 123}])
        loaded = skill_evidence({'id': 'input-a', 'type': 'userMessage',
                                 'content': [{'type': 'skill', 'name': 'demo', 'path': '/skills/demo/SKILL.md'}]})
        self.assertEqual(loaded[0]['evidence'], 'loaded')

    def test_mentions_failed_commands_and_searches_are_not_usage(self):
        for item in [
            {'type': 'commandExecution', 'command': 'cat /skills/demo/SKILL.md || true', 'status': 'completed', 'exitCode': 0, 'commandActions': [{'type': 'read', 'path': '/skills/demo/SKILL.md'}]},
            {'type': 'agentMessage', 'text': 'I used /skills/demo/SKILL.md'},
            {'type': 'commandExecution', 'status': 'failed', 'exitCode': 1, 'commandActions': [{'type': 'read', 'path': '/skills/demo/SKILL.md'}]},
            {'type': 'commandExecution', 'status': 'completed', 'exitCode': 0, 'commandActions': [{'type': 'search', 'path': '/skills/demo/SKILL.md'}]},
            {'type': 'userMessage', 'content': [{'type': 'text', 'text': '$demo'}]},
        ]:
            self.assertEqual(skill_evidence({'id': 'x', **item}), [])

    def test_deduplicated_paths_and_exact_filename(self):
        item = {'id': 'x', 'type': 'commandExecution', 'status': 'completed', 'exitCode': 0,
                'commandActions': [{'type': 'read', 'path': p} for p in ['/s/demo/SKILL.md', '/s/demo/SKILL.md', '/s/demo/SKILL.md.bak']]}
        self.assertEqual(len(skill_evidence(item)), 1)
        item['command'] = 'cat /s/demo/SKILL.md && cat /s/demo/SKILL.md'
        self.assertEqual(len(skill_evidence(item)), 1)
