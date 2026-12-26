import unittest
from pathlib import Path
from unittest.mock import patch
from aidw_core.knowledge.notes import kb_search


class SearchTest(unittest.TestCase):
    def test_accent_ranking_limit_and_missing_terms(self):
        notes = {
            'one': {'key': 'one', 'title': 'Decisão', 'path': Path('one.md'), 'meta': {'aliases': ['Escolha']}},
            'two': {'key': 'two', 'title': 'Outro', 'path': Path('two.md'), 'meta': {}},
            'index': {'key': 'index', 'title': 'Index', 'path': Path('index.md'), 'meta': {}},
        }
        contents = {'one.md': 'Decisão e escolha\nDetalhe', 'two.md': 'uma decisão', 'index.md': 'decisão'}
        with patch.object(Path, 'read_text', lambda path, **kwargs: contents[path.name]):
            hits = kb_search(notes, 'DECISAO', limit=1)
            self.assertEqual([hit['key'] for hit in hits], ['one'])
            self.assertEqual(kb_search(notes, 'decisao ausente'), [])
