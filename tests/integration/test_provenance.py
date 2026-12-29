from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from aidw_core.knowledge import provenance
from aidw_core.knowledge.notes import kb_load


class ProvenanceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="aidw-provenance-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.repo = self.base / "Payments"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.ctx_dir = self.base / "ctx"
        self.kb = self.ctx_dir / "conhecimento"
        (self.kb / "sistemas").mkdir(parents=True)
        self.ctx = {"dir": self.ctx_dir, "knowledge": {"dir": "conhecimento"},
                    "systems": {"payments": {"repos": [self.repo.as_posix()]}}}

    def git(self, *args: str, check: bool = True):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=check, capture_output=True,
                              text=True, encoding="utf-8").stdout.strip()

    def write(self, rel: str, text: str) -> None:
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def commit(self, message: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def test_parse_ref_find_repo_and_base_ref(self) -> None:
        self.assertEqual(provenance.parse_ref("Payments:src/Api/PaymentController.cs#3F2A1C9D0B7E"),
                         {"repo": "Payments", "path": "src/Api/PaymentController.cs", "blob": "3f2a1c9d0b7e"})
        self.assertEqual(provenance.parse_ref("Payments:src/A.cs"),
                         {"repo": "Payments", "path": "src/A.cs", "blob": ""})
        self.assertEqual(provenance.parse_ref("Payments:src/A.cs#"),
                         {"repo": "Payments", "path": "src/A.cs", "blob": ""})
        for bad in ("no-colon", ":src/A.cs", "Payments:", "", "Payments:#1234567890ab"):
            self.assertIsNone(provenance.parse_ref(bad), bad)
        self.assertEqual(provenance.find_repo(self.ctx, "payments"), self.repo)
        self.assertEqual(provenance.find_repo(self.ctx, "PAYMENTS"), self.repo)
        self.assertIsNone(provenance.find_repo(self.ctx, "missing"))

        other = self.base / "Other" / "Payments"
        duplicate = {"systems": {"a": {"repos": [self.repo.as_posix()]},
                                 "b": {"repos": [other.as_posix()]}}}
        with self.assertRaises(ValueError):
            provenance.find_repo(duplicate, "Payments")
        self.assertEqual(provenance.find_repo(duplicate, "other/payments"), other)
        rows = provenance.check_note(duplicate, {"meta": {"codigo": ["Payments:src/A.cs#0123456789ab"]}},
                                     date(2026, 12, 26))
        self.assertEqual(rows[0]["status"], "unknown", "an ambiguous name does not break the other notes")
        same = {"systems": {"a": {"repos": [self.repo.as_posix()]},
                            "b": {"repos": [self.repo.as_posix()]}}}
        self.assertEqual(provenance.find_repo(same, "Payments"), self.repo)

        self.write("src/A.cs", "one\n")
        self.commit("first")
        self.assertEqual(provenance.base_ref(self.repo), "main")
        self.write("src/A.cs", "two\n")
        first = self.commit("second")
        self.git("update-ref", "refs/remotes/origin/main", first)
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        self.assertEqual(provenance.base_ref(self.repo), "origin/main")
        self.assertEqual(provenance.blob_of(self.repo, "main", "src/A.cs"),
                         self.git("rev-parse", "main:src/A.cs"))
        self.assertEqual(provenance.blob_of(self.repo, "main", "src/missing.cs"), "")

    def test_declared_base_branch_wins_over_the_remote_default(self) -> None:
        self.write("src/Old.cs", "old\n")
        old = self.commit("old default")
        self.git("update-ref", "refs/remotes/origin/RDM-1", old)
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/RDM-1")
        self.write("src/New.cs", "new\n")
        self.git("update-ref", "refs/remotes/origin/develop", self.commit("new"))
        note = self.kb / "sistemas" / "nota.md"
        note.write_bytes(b"---\ntipo: sistema\nresumo: x\n---\n")
        system = self.ctx["systems"]["payments"]

        with self.assertRaisesRegex(ValueError, "origin/RDM-1"):
            provenance.stamp("sistemas/nota.md", ["Payments:src/New.cs"], self.ctx)

        blob = provenance.blob_of(self.repo, "main", "src/New.cs")[:12]
        for base in ("develop", "origin/develop", {"payments": "develop"}):
            with self.subTest(base=base):
                system["base"] = base
                self.assertEqual(provenance.base_ref(self.repo, provenance.declared_base(self.ctx, self.repo)),
                                 "origin/develop")
                self.assertEqual(provenance.stamp("sistemas/nota.md", ["Payments:src/New.cs"], self.ctx),
                                 [f"Payments:src/New.cs#{blob}"])
        row = {"meta": {"codigo": [f"Payments:src/New.cs#{blob}"]}}
        self.assertEqual(provenance.check_note(self.ctx, row, date(2026, 12, 26))[0]["status"], "current")

        system["base"] = {"Other": "develop"}
        self.assertEqual(provenance.declared_base(self.ctx, self.repo), "", "a folder left out uses the default")
        system["base"] = "main"
        self.assertEqual(provenance.base_ref(self.repo, "main"), "main", "only local: the local branch")

        system["base"] = "gone"
        before = note.read_bytes()
        with self.assertRaisesRegex(ValueError, "gone"):
            provenance.stamp("sistemas/nota.md", ["Payments:src/New.cs"], self.ctx)
        self.assertEqual(note.read_bytes(), before)
        self.assertEqual(provenance.check_note(self.ctx, row, date(2026, 12, 26))[0]["status"], "unknown",
                         "a wrong base is not reported as a missing file")

    def test_check_note_statuses_across_content_changes(self) -> None:
        file = "src/Conta Corrente/Serviço.cs"
        self.write(file, "v1\n")
        self.commit("v1")
        blob1 = provenance.blob_of(self.repo, provenance.base_ref(self.repo), file)
        self.assertTrue(blob1)
        today = date(2026, 12, 26)

        def note(ref: str, updated: str = "2026-01-01") -> dict:
            return {"key": "nota", "meta": {"codigo": [ref], "atualizado": updated}}

        ref1 = f"Payments:{file}#{blob1[:12]}"
        got = provenance.check_note(self.ctx, note(ref1), today)
        self.assertEqual(got, [{"ref": ref1, "status": "current", "current": blob1[:12]}])

        # same content after a squash keeps the content hash, even with a different commit
        self.write(file, "v2\n")
        self.commit("v2")
        blob2 = provenance.blob_of(self.repo, "main", file)
        got = provenance.check_note(self.ctx, note(ref1), today)
        self.assertEqual((got[0]["status"], got[0]["current"]), ("changed", blob2[:12]))

        self.git("checkout", "-qb", "feature")
        self.write(file, "v3 final\n")
        feature_commit = self.commit("v3 on feature")
        blob3 = provenance.blob_of(self.repo, feature_commit, file)
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--squash", "feature")
        self.commit("squash feature")
        ref3 = f"Payments:{file}#{blob3[:12]}"
        got = provenance.check_note(self.ctx, note(ref3), today)
        self.assertEqual(got[0]["status"], "current")
        self.assertNotEqual(self.git("rev-parse", "HEAD"), feature_commit)

        # rename -> missing
        renamed = "src/renamed.cs"
        self.git("mv", file, renamed)
        self.commit("rename")
        got = provenance.check_note(self.ctx, note(ref3), today)
        self.assertEqual((got[0]["status"], got[0]["current"]), ("missing", ""))

        # a note updated yesterday may describe code not merged yet
        old_renamed = provenance.blob_of(self.repo, "main", renamed)
        self.write(renamed, "changed after rename\n")
        self.commit("change renamed")
        changed_ref = f"Payments:{renamed}#{old_renamed[:12]}"
        got = provenance.check_note(self.ctx, note(changed_ref, "2026-12-25"), today)
        self.assertEqual(got[0]["status"], "unmerged")
        got = provenance.check_note(self.ctx, note(changed_ref, "2026-12-12"), today)
        self.assertEqual(got[0]["status"], "changed", "exactly 14 days is no longer recent")

        # repository absent from the machine or not configured, and reference without a hash -> unknown
        absent_ref = "Absent:src/X.cs#0123456789ab"
        got = provenance.check_note(self.ctx, note(absent_ref), today)
        self.assertEqual((got[0]["status"], got[0]["current"]), ("unknown", ""))
        absent_ctx = {"dir": self.ctx_dir, "knowledge": {"dir": "conhecimento"},
                      "systems": {"absent": {"repos": [(self.base / "Absent").as_posix()]}}}
        got = provenance.check_note(absent_ctx, note(absent_ref), today)
        self.assertEqual((got[0]["status"], got[0]["current"]), ("unknown", ""))
        unknown_ctx = {"dir": self.ctx_dir, "knowledge": {"dir": "conhecimento"}, "systems": {}}
        got = provenance.check_note(unknown_ctx, note(absent_ref), today)
        self.assertEqual((got[0]["status"], got[0]["current"]), ("unknown", ""))
        no_hash = f"Payments:{renamed}"
        got = provenance.check_note(self.ctx, note(no_hash), today)
        self.assertEqual(got[0]["status"], "unknown")

        # many references of one repository use a single cat-file process
        multi = {"key": "multi", "meta": {"codigo": [changed_ref, f"Payments:{renamed}",
                                                        "Payments:src/gone.cs#0123456789ab"],
                                          "atualizado": "2026-01-01"}}
        calls = []
        real = provenance._git

        def spy(repo, *args, stdin=None):
            if "cat-file" in args:
                calls.append(args)
            return real(repo, *args, stdin=stdin)

        with patch.object(provenance, "_git", side_effect=spy):
            got = provenance.check_note(self.ctx, multi, today)
        self.assertEqual([r["status"] for r in got], ["changed", "unknown", "missing"])
        self.assertEqual(len(calls), 1)
        calls.clear()
        with patch.object(provenance, "_git", side_effect=spy):
            provenance.check_notes(self.ctx, [multi] * 5, today)
        self.assertEqual(len(calls), 1, "several notes of one repository share the process")

    def test_stamp_preserves_crlf_bom_and_fields_and_refuses_unsafe_paths(self) -> None:
        file = "src/Serviços/Conta Final.cs"
        self.write(file, "content v1\n")
        self.commit("v1")
        blob = provenance.blob_of(self.repo, "main", file)
        note = self.kb / "sistemas" / "nota.md"
        original = ("\ufeff---\r\ntipo: sistema\r\nresumo: x\r\natualizado: 2026-12-01\r\n"
                    "codigo: [\"Old:x.cs#000000000000\"]\r\n---\r\n\r\n# Nota\r\nCorpo ção\r\n")
        note.write_bytes(original.encode("utf-8"))

        stamped = provenance.stamp("sistemas/nota.md", [f"Payments:{file}"], self.ctx)
        expected_ref = f"Payments:{file}#{blob[:12]}"
        self.assertEqual(stamped, [expected_ref])
        raw = note.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(raw.replace(b"\r\n", b"").find(b"\n"), -1, "every newline stays CRLF")
        expected = original.replace("codigo: [\"Old:x.cs#000000000000\"]",
                                    f'codigo: ["{expected_ref}"]')
        self.assertEqual(raw.decode("utf-8"), expected)
        text_after = raw.decode("utf-8-sig")
        self.assertLess(text_after.index("resumo:"), text_after.index("atualizado:"))
        self.assertLess(text_after.index("atualizado:"), text_after.index("codigo:"))
        self.assertEqual(text_after.split("---\r\n", 2)[2], "\r\n# Nota\r\nCorpo ção\r\n")

        # a new content updates the hash, still touching only the codigo line
        self.write(file, "content v2\n")
        self.commit("v2")
        blob2 = provenance.blob_of(self.repo, "main", file)
        stamped2 = provenance.stamp("sistemas/nota.md", [expected_ref], self.ctx)
        expected_ref2 = f"Payments:{file}#{blob2[:12]}"
        self.assertEqual(stamped2, [expected_ref2])
        self.assertEqual(note.read_bytes().decode("utf-8"), expected.replace(expected_ref, expected_ref2))

        before = note.read_bytes()
        for bad in (note.as_posix(), "sistemas/../sistemas/nota.md", "sistemas/missing.md", "../fora.md"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    provenance.stamp(bad, [f"Payments:{file}"], self.ctx)
                self.assertEqual(note.read_bytes(), before)

        for bad in ([f"Payments:{file}", "Payments:src/gone.cs"], ["Payments:../x.cs"], ["Payments:/etc/x"],
                    ["Absent:src/X.cs"], ["no-colon"], []):
            with self.subTest(refs=bad):
                with self.assertRaises(ValueError):
                    provenance.stamp("sistemas/nota.md", bad, self.ctx)
                self.assertEqual(note.read_bytes(), before, "nothing is written when a reference is refused")

        # note without codigo gets the line before the closing delimiter, rest untouched
        plain = self.kb / "sistemas" / "plain.md"
        plain_bytes = b"---\ntipo: sistema\nresumo: y\n---\n\n# Plain\n"
        plain.write_bytes(plain_bytes)
        provenance.stamp("sistemas/plain.md", [f"Payments:{file}"], self.ctx)
        self.assertEqual(plain.read_bytes(), plain_bytes.replace(
            b"resumo: y\n---\n", f'resumo: y\ncodigo: ["{expected_ref2}"]\n---\n'.encode("utf-8")))

    def test_affected_matches_repository_and_paths(self) -> None:
        file = "src/Conta Corrente/Serviço.cs"
        self.write(file, "x\n")
        self.commit("x")
        blob = provenance.blob_of(self.repo, "main", file)[:12]
        docs = {
            "a": "---\ntipo: sistema\nresumo: a\ncodigo: [\"Payments:src/Conta Corrente/Serviço.cs#%s\"]\n---\n" % blob,
            "b": "---\ntipo: sistema\nresumo: b\ncodigo:\n  - \"payments:src/other.cs#%s\"\n---\n" % blob,
            "c": "---\ntipo: sistema\nresumo: c\n---\n",
        }
        for key, text in docs.items():
            (self.kb / "sistemas" / f"{key}.md").write_text(text, encoding="utf-8")
        notes = kb_load(self.kb)[0]
        cited = lambda repo, paths: list(provenance.affected(notes, repo, paths))
        self.assertEqual(provenance.affected(notes, "Payments", [file]), {"a": [f"Payments:{file}"]})
        self.assertEqual(cited(self.repo, [file]), ["a"], "the repository folder works like its name")
        self.assertEqual(cited("PAYMENTS", ["src/other.cs", file]), ["a", "b"])
        self.assertEqual(cited("Payments", ["src/other.cs"]), ["b"])
        self.assertEqual(cited("Other", [file]), [])
        self.assertEqual(cited("Payments", []), [])
        notes["a"]["meta"]["codigo"] = [f"Legacy/Payments:{file}#{blob}"]
        self.assertEqual(cited("C:/Legacy/Payments", [file]), ["a"])
        self.assertEqual(cited("C:/New/Payments", [file]), [])


if __name__ == "__main__":
    unittest.main()
