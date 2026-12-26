import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from handoff_contract import path_valid
from skill_registry import discover_skills


class AppRouterPaths(unittest.TestCase):
    def test_literal_segments_do_not_expand_task_scope(self):
        for path in ('src/app/[locale]/contact/page.tsx', 'src/app/api/auth/[...nextauth]/route.ts',
                     'src/app/admin/inquiries/[id]/page.tsx', 'src/app/[locale]/products/[slug]/'):
            self.assertTrue(path_valid(path), path)
        for path in ('src/app/[a-z]/', 'src/app/[unknown]/', 'src/app/[id].ts', 'src/[id]/route.ts',
                     'src/app/[locale]/../api/', 'src/app/*', 'src/app/?', 'src/app/{id}/'):
            self.assertFalse(path_valid(path), path)

    def test_plugin_namespace_is_matched_only_in_the_declared_plugin(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'computer-use' / '1.0' / 'skills'
            entry = root / 'computer-use' / 'SKILL.md'
            entry.parent.mkdir(parents=True)
            entry.write_text('fixture', encoding='utf-8')
            result = discover_skills({'skillRoots': [str(root)]},
                                     ['computer-use:computer-use', 'other:computer-use'])
            self.assertEqual(result['computer-use:computer-use']['path'], entry.resolve().as_posix())
            self.assertEqual(result['other:computer-use']['status'], 'missing')
