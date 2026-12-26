import unittest
from aidw_core.knowledge.notes import kb_find


class FindTest(unittest.TestCase):
    def test_alias_and_missing(self):
        note = {"title": "Decisão", "meta": {"aliases": ["Escolha"]}}
        notes = {"decision": note}
        self.assertIs(kb_find(notes, "escolha"), note)
        self.assertIsNone(kb_find(notes, "absent"))
