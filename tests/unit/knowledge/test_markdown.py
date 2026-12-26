import unittest
from aidw_core.knowledge.markdown import kb_frontmatter, kb_norm, md_table


class MarkdownTest(unittest.TestCase):
    def test_frontmatter_lists_and_unterminated_header(self):
        self.assertEqual(kb_frontmatter('---\naliases: [one, two]\n---\nBody'),
                         ({'aliases': ['one', 'two']}, 'Body'))
        self.assertEqual(kb_frontmatter('---\nmissing end'), ({}, '---\nmissing end'))

    def test_table_and_accent_normalization(self):
        self.assertEqual(md_table('| Name | Value |\n| --- | --- |\n| A | 1 |\nend'),
                         [{'name': 'A', 'value': '1'}])
        self.assertEqual(kb_norm('Decisão'), 'decisao')
