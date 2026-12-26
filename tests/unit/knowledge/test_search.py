import unittest
from pathlib import Path
from unittest.mock import patch
from aidw_core.knowledge.notes import kb_load, kb_search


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
            self.assertEqual(set(hits[0]), {'key', 'path', 'tipo', 'resumo', 'score', 'lines'},
                             "a complete match has no partial fields")
            partial = kb_search(notes, 'decisao ausente')
            self.assertEqual([hit['key'] for hit in partial], ['one', 'two'], "both tie with one word found")
            self.assertTrue(all(hit['partial'] and hit['missing'] == ['ausente'] for hit in partial))

    def test_partial_keeps_only_the_most_words_and_ignores_short_ones(self):
        notes = {
            'a': {'key': 'a', 'title': 'A', 'path': Path('a.md'), 'meta': {}, 'raw': 'alpha beta'},
            'b': {'key': 'b', 'title': 'B', 'path': Path('b.md'), 'meta': {}, 'raw': 'alpha beta'},
            'c': {'key': 'c', 'title': 'C', 'path': Path('c.md'), 'meta': {}, 'raw': 'alpha'},
        }
        hits = kb_search(notes, 'alpha beta gamma')
        self.assertEqual([hit['key'] for hit in hits], ['a', 'b'], "only the notes tied at the highest count")
        self.assertTrue(all(hit['partial'] and hit['missing'] == ['gamma'] for hit in hits))
        self.assertEqual(len(kb_search(notes, 'alpha beta gamma', limit=1)), 1, "the limit applies to partial results")

        short = {
            'with_short': {'key': 'with_short', 'title': 'S', 'path': Path('s.md'), 'meta': {}, 'raw': 'alpha xy'},
            'with_word': {'key': 'with_word', 'title': 'W', 'path': Path('w.md'), 'meta': {}, 'raw': 'alpha beta'},
        }
        self.assertEqual([hit['key'] for hit in kb_search(short, 'alpha beta xy')], ['with_word'],
                         "xy has fewer than 3 letters and does not count")

    def test_no_partial_for_a_single_word_or_when_nothing_matches(self):
        notes = {'a': {'key': 'a', 'title': 'A', 'path': Path('a.md'), 'meta': {}, 'raw': 'alpha beta'}}
        self.assertEqual(kb_search(notes, 'gamma'), [])
        self.assertEqual(kb_search(notes, 'gamma delta'), [])
        hits = kb_search(notes, 'alpha gamma')
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]['key'], hits[0]['partial'], hits[0]['missing']), ('a', True, ['gamma']))

    def test_raw_skips_the_disk(self):
        notes = {'a': {'key': 'a', 'title': 'A', 'path': Path('a.md'), 'meta': {}, 'raw': 'alpha beta'}}
        with patch.object(Path, 'read_text', side_effect=AssertionError('read from disk')):
            self.assertEqual([hit['key'] for hit in kb_search(notes, 'alpha beta')], ['a'])
            self.assertEqual([hit['key'] for hit in kb_search(notes, 'alpha gamma')], ['a'])

    def test_load_stores_raw_with_lf_and_search_uses_it(self):
        base = Path('/base')
        path = base / 'nota.md'
        text = '---\r\ntipo: conceito\r\n---\r\n\r\nalpha\r\nbeta\r\n'
        with patch.object(Path, 'rglob', lambda self, pattern: [path]), \
             patch.object(Path, 'read_text', lambda self, **kwargs: text):
            notes, _ = kb_load(base)
        self.assertEqual(notes['nota']['raw'], '---\ntipo: conceito\n---\n\nalpha\nbeta\n')
        with patch.object(Path, 'read_text', side_effect=AssertionError('read from disk')):
            hits = kb_search(notes, 'alpha beta')
        self.assertEqual([hit['key'] for hit in hits], ['nota'])
