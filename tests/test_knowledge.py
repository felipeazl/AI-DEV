from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from helpers import REPO, Sandbox, environment, git, make_sandbox, run_aidw


class KnowledgeTest(Sandbox):
    """`aidw.py kb`: the context's knowledge base."""

    def test_show_brief_and_collect(self) -> None:
        """Flow v3: `kb show --brief` without the list of who cites the note, and `kb collect <id>` gathering what the
        demand learned (*Knowledge base* sections, learnings, the summary's notes and the plan's decisions) for
        /aidw:done."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve())
            full = run_aidw(root, "kb", "show", "sistema-a")
            brief = run_aidw(root, "kb", "show", "sistema-a", "--brief")
            self.assertEqual(brief.returncode, 0, brief.stderr)
            self.assertIn("## Cited by", full.stdout)
            self.assertNotIn("## Cited by", brief.stdout)
            self.assertIn("cited by 2 note(s)", brief.stdout)

            demand = root / "contexts" / "exemplo" / "demandas" / "us-9"
            demand.mkdir(parents=True)
            (demand / "exploration-route.md").write_text(
                "# Exploration\n\n## Q1 where\n- fact\n\n## Knowledge base\n- new → [[sistema-a]]: route X — `a.cs:1`\n",
                encoding="utf-8")
            (demand / "plan-us-9.md").write_text(
                "# Plan v1\n\n## Decisions made\n| 1 | Topic | Decision | user, 2026-10-23 |\n\n## Goal\nx\n",
                encoding="utf-8")
            (demand / "plan-us-9-v1.md").write_text("## Decisions made\nstale\n", encoding="utf-8")
            (demand / "review-us-9-r1.md").write_text("### R1-01 — SUGGESTION — `a.cs:2`\n", encoding="utf-8")
            (demand / "learnings-us-9.md").write_text("- Tech Lead decision → [[sistema-a]]\n", encoding="utf-8")
            (demand / "summary-us-9.md").write_text("# Summary\n\n## Knowledge\n- `sistemas/sistema-a.md` — core\n",
                                                    encoding="utf-8")
            (demand / "metrics.md").write_text("## Knowledge base\n- never collected\n", encoding="utf-8")
            out = run_aidw(root, "kb", "collect", "us-9")
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            text = (demand / "collect-us-9.md").read_text(encoding="utf-8")
            self.assertIn("## exploration-route.md", text)
            self.assertIn("route X", text)
            self.assertNotIn("## Q1", text, "only the report's Knowledge base section")
            self.assertIn("user, 2026-10-23", text)
            self.assertNotIn("stale", text, "the plan's old version does not go in")
            self.assertNotIn("review-us-9-r1.md", text, "a report without the section does not go in")
            self.assertIn("Tech Lead decision", text)
            self.assertIn("(notes cited by the summary)", text)
            self.assertNotIn("never collected", text, "the metrics are not collected")
            self.assertNotEqual(run_aidw(root, "kb", "collect", "does-not-exist").returncode, 0)

            # a refinement: the answered questions of each card are decisions; the open ones are not collected
            ref = root / "contexts" / "exemplo" / "demandas" / "ref-sprint-48"
            ref.mkdir(parents=True)
            (ref / "refine-us-1.md").write_text(
                "# Refinamento\n\n## Dúvidas\n\n**Escopo**\n- **D1. Ainda aberta?** contexto *Para:* PO\n\n"
                "**Respondidas em 01/12**\n- **D2.** Só os 5 campos do card (PO, 01/12). *Para:* PO\n\n"
                "## Fontes\nsummary-us-1.md\n", encoding="utf-8")
            (ref / "refine-ref-sprint-48.md").write_text("# Refinamento\n\n## Quem responde\n**PO** — us-1 D1\n",
                                                         encoding="utf-8")
            out = run_aidw(root, "kb", "collect", "ref-sprint-48")
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            text = (ref / "collect-ref-sprint-48.md").read_text(encoding="utf-8")
            self.assertIn("## refine-us-1.md", text)
            self.assertIn("Só os 5 campos do card (PO, 01/12)", text)
            self.assertIn("**Respondidas em 01/12**", text)
            self.assertNotIn("Ainda aberta", text, "open questions are not decisions")
            self.assertNotIn("summary-us-1.md", text, "the next heading ends the group")
            self.assertNotIn("refine-ref-sprint-48.md", text, "the index has no answered group")

    def test_collect_redacts_secrets(self) -> None:
        """`kb collect` masks secrets in the collected sections per source file, warns, and reports the counts."""
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve())
            demand = root / "contexts" / "exemplo" / "demandas" / "us-redact"
            demand.mkdir(parents=True)
            password = "".join(("Senh", "a-Fict", "icia!9"))
            token = "ghp_" + "a" * 36
            cpf = "123." + "456.789-01"
            (demand / "exploration-us-redact.md").write_text(
                "# Exploration\n\n## Knowledge base\n"
                f"- password={password}\n- access_token: {token}\n- CPF {cpf}\n",
                encoding="utf-8")
            (demand / "learnings-us-redact.md").write_text(f"- Pwd={password}\n", encoding="utf-8")
            (demand / "review-us-redact-r1.md").write_text(
                f"## Knowledge base\n- token: {token}\n", encoding="utf-8")
            out = run_aidw(root, "kb", "collect", "us-redact", "--json")
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            result = json.loads(out.stdout)
            self.assertEqual(result["redacted"], {"exploration-us-redact.md": 3, "learnings-us-redact.md": 1,
                                                  "review-us-redact-r1.md": 1})
            text = (demand / "collect-us-redact.md").read_text(encoding="utf-8")
            for secret in (password, token, cpf):
                self.assertNotIn(secret, text)
            self.assertIn("password=[REMOVED]", text)
            self.assertIn("access_token: [REMOVED]", text)
            self.assertIn("CPF [REMOVED]", text)
            self.assertIn("Pwd=[REMOVED]", text)
            text_out = run_aidw(root, "kb", "collect", "us-redact")
            self.assertEqual(text_out.returncode, 0, text_out.stdout + text_out.stderr)
            self.assertIn("[warn]", text_out.stdout)
            self.assertIn("masked 5 secret(s)", text_out.stdout)
            self.assertIn("exploration-us-redact.md (3)", text_out.stdout)
            for secret in (password, token, cpf):
                self.assertNotIn(secret, text_out.stdout)

    def test_knowledge_base(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve())
            wt = self
            kb = root / "contexts" / "exemplo" / "conhecimento"
            code, chk = wt.aidw_json(root, "kb", "check", "--json")
            self.assertEqual((code, chk["errors"], chk["notes"]), (0, [], 4), chk)

            code, a = wt.aidw_json(root, "kb", "show", "sistema-a", "--json")
            self.assertEqual(code, 0, a)
            self.assertEqual([l["key"] for l in a["links"]], ["sistema-b", "contrato-ab", "solicitacao"])
            self.assertEqual([b["key"] for b in a["backlinks"]], ["contrato-ab", "solicitacao"],
                             "[[sistemas/sistema-a.md|A]] also counts as a link to sistema-a")
            code, b = wt.aidw_json(root, "kb", "show", "sistema-b", "--json")
            self.assertEqual(b["meta"]["sistemas"], ["sistema-b"], "a block list, as Obsidian writes it")
            code, alias = wt.aidw_json(root, "kb", "show", "Protocolo", "--json")
            self.assertEqual(alias["key"], "solicitacao", "found by the alias, case-insensitive")
            code, miss = wt.aidw_json(root, "kb", "show", "does-not-exist", "--json")
            self.assertEqual(code, 1)

            code, found = wt.aidw_json(root, "kb", "search", "solicitacao", "--json")
            self.assertEqual(found["hits"][0]["key"], "solicitacao", "without the accent finds 'Solicitação'; the title weighs more")
            self.assertEqual({h["key"] for h in found["hits"]}, {"solicitacao", "sistema-a"})

            code, idx = wt.aidw_json(root, "kb", "index", "--json")
            index = (kb / "index.md").read_text(encoding="utf-8")
            self.assertIn("## Systems (2)", index)
            self.assertIn("| [[solicitacao\\|Solicitação]] | pedido, request |", index)
            code, chk = wt.aidw_json(root, "kb", "check", "--json")
            self.assertEqual(chk["errors"], [], "the generated index does not break the check")

            self.assertEqual(run_aidw(root, "apply").returncode, 0)
            gen = (root / ".aidw" / "contexts" / "exemplo" / "agents" / "coder.md").read_text(encoding="utf-8")
            system = (root / ".aidw" / "contexts" / "exemplo" / "systems" / "sistema-a.md").read_text(encoding="utf-8")
            self.assertIn(f"- Knowledge: `{(kb / 'sistemas' / 'sistema-a.md').as_posix()}`", system)
            self.assertIn("kb show <system|note>", gen)
            self.assertIn("a fact, not a rule", gen, "the note describes; the team guide and the policies decide")

            long_note = kb / "integracoes" / "contrato-ab.md"
            long_note.write_text(long_note.read_text(encoding="utf-8").replace("atualizado: 2026-10-07", "atualizado: 2020-01-01")
                                 + "".join(f"- line {i}\n" for i in range(160)), encoding="utf-8")
            code, chk = wt.aidw_json(root, "kb", "check", "--json")
            self.assertEqual(chk["errors"], [], "size and age are warnings, not errors")
            warnings = "\n".join(chk["warnings"])
            self.assertIn("contrato-ab.md: 1", warnings)
            self.assertIn("split into linked notes", warnings)
            self.assertIn("last checked on 2020-01-01", warnings)
            self.assertNotIn("solicitacao.md: last checked", warnings)

            (kb / "sistemas" / "sistema-b.md").unlink()
            (kb / "integracoes" / "quebrada.md").write_text(
                "---\ntipo: integracao\nresumo: x\nsistemas: [sistema-z]\natualizado: 2026-10-07\n---\n\n"
                "See [[inexistente]]. Password=abc12345\n", encoding="utf-8")
            (kb / "conceitos" / "sistema-a.md").write_text("---\ntipo: conceito\nresumo: x\n---\n", encoding="utf-8")
            code, chk = wt.aidw_json(root, "kb", "check", "--json")
            self.assertEqual(code, 1)
            errors = "\n".join(chk["errors"])
            for expected in ("repeated name 'sistema-a'", "broken link [[sistema-b]]", "broken link [[inexistente]]",
                             "`fontes` is missing", "sistema-z", "looks like a secret"):
                self.assertIn(expected, errors)
            self.assertTrue(any("system 'sistema-b' has no note" in w for w in chk["warnings"]), chk["warnings"])
            code, ctx = wt.aidw_json(root, "context", "check", "exemplo", "--json")
            self.assertEqual(code, 1)
            self.assertTrue(any(e.startswith("knowledge base:") for e in ctx["errors"]), ctx)

            code, made = wt.aidw_json(root, "context", "create", "novo", "--description", "Novo", "--json")
            novo = root / "contexts" / "novo"
            self.assertIn('[knowledge]\ndir = "conhecimento"', (novo / "context.toml").read_text(encoding="utf-8"))
            self.assertIn("# Knowledge base — Novo", (novo / "conhecimento" / "README.md").read_text(encoding="utf-8"))
            self.assertTrue((novo / "conhecimento" / "demandas").is_dir())
            graph = json.loads((novo / ".obsidian" / "graph.json").read_text(encoding="utf-8"))
            self.assertIn("path:conhecimento/sistemas", [g["query"] for g in graph["colorGroups"]],
                          "the vault is the context folder: the colors point inside the base")

    def test_vault_in_the_context_upstream_and_harvest(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            root = make_sandbox(tmp)
            wt = self
            ctx_dir = root / "contexts" / "exemplo"
            kb = ctx_dir / "conhecimento"
            note = kb / "sistemas" / "sistema-b.md"
            note.write_text(note.read_text(encoding="utf-8") + "\nFollows the policy [[regra]].\n", encoding="utf-8")
            code, chk = wt.aidw_json(root, "kb", "check", "--json")
            self.assertEqual(chk["errors"], [], "[[regra]] finds policies/regra.md: the vault is the context folder")
            code, b = wt.aidw_json(root, "kb", "show", "sistema-b", "--json")
            self.assertTrue(b["links"][0]["outside"][0].endswith("policies/regra.md"), b["links"])

            (kb / "conceitos" / "guia.md").write_text(
                "---\ntipo: conceito\nresumo: x\natualizado: 2026-10-07\n---\n\n[[sistema-a]]\n", encoding="utf-8")
            wt.aidw_json(root, "kb", "index", "--json")
            code, chk = wt.aidw_json(root, "kb", "check", "--json")
            self.assertTrue(any("'guia' also exists in shared/guia.md" in w for w in chk["warnings"]), chk)
            self.assertFalse(any("index.md out of date" in w for w in chk["warnings"]))
            (kb / "conceitos" / "guia.md").unlink()
            code, chk = wt.aidw_json(root, "kb", "check", "--json")
            self.assertTrue(any("index.md out of date" in w for w in chk["warnings"]), chk)
            wt.aidw_json(root, "kb", "index", "--json")
            self.assertIn("[[conhecimento/README|README]]", (kb / "index.md").read_text(encoding="utf-8"))

            guide = tmp / "guideline"
            guide.mkdir()
            for args in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"], ["config", "user.name", "t"],
                         ["commit", "-q", "--allow-empty", "-m", "first"]):
                subprocess.run(["git", "-C", str(guide), *args], check=True)
            first = subprocess.run(["git", "-C", str(guide), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
            toml = ctx_dir / "context.toml"
            toml.write_text(toml.read_text(encoding="utf-8") + f'\n[upstream.guia]\nrepo = "{guide.as_posix()}"\n'
                            f'synced = "{first}"\ncovers = ["shared/guia.md"]\n', encoding="utf-8")
            code, ctx = wt.aidw_json(root, "context", "check", "exemplo", "--json")
            self.assertFalse(any("upstream" in w for w in ctx["warnings"]), "up to date: no warning")
            subprocess.run(["git", "-C", str(guide), "commit", "-q", "--allow-empty", "-m", "AutoMapper forbidden"], check=True)
            code, ctx = wt.aidw_json(root, "context", "check", "exemplo", "--json")
            self.assertTrue(any("upstream guia" in w and "AutoMapper forbidden" in w for w in ctx["warnings"]), ctx)

            # a checkout with a remote: `context check --upstream` fetches and compares with the remote, not the checkout
            clone = tmp / "guideline-clone"
            subprocess.run(["git", "clone", "--no-hardlinks", "-q", str(guide), str(clone)], check=True)
            head = subprocess.run(["git", "-C", str(guide), "rev-parse", "HEAD"], capture_output=True,
                                  text=True).stdout.strip()
            toml.write_text(toml.read_text(encoding="utf-8").replace(f'repo = "{guide.as_posix()}"\nsynced = "{first}"',
                            f'repo = "{clone.as_posix()}"\nsynced = "{head}"'), encoding="utf-8")
            code, up = wt.aidw_json(root, "context", "check", "--upstream", "--json")
            self.assertEqual((code, up["warnings"]), (0, []), "clone up to date")
            subprocess.run(["git", "-C", str(guide), "commit", "-q", "--allow-empty", "-m", "New rule"], check=True)
            code, up = wt.aidw_json(root, "context", "check", "--upstream", "--no-fetch", "--json")
            self.assertEqual(up["warnings"], [], "without fetch the remote ref is the old one")
            code, up = wt.aidw_json(root, "context", "check", "--upstream", "--json")
            self.assertTrue(any("after" in w and "New rule" in w for w in up["warnings"]), up)
            self.assertTrue(any("behind" in w and "pull" in w for w in up["warnings"]), up)
            # the full check (default: the active context) fetches the upstreams too; --no-fetch does not
            subprocess.run(["git", "-C", str(guide), "commit", "-q", "--allow-empty", "-m", "Newer rule"], check=True)
            code, ctx = wt.aidw_json(root, "context", "check", "--no-fetch", "--json")
            self.assertFalse(any("Newer rule" in w for w in ctx["warnings"]), ctx)
            code, ctx = wt.aidw_json(root, "context", "check", "--json")
            self.assertTrue(any("upstream guia" in w and "Newer rule" in w for w in ctx["warnings"]), ctx)
            code, out = wt.aidw_json(root, "context", "check", "outro", "--upstream", "--json")
            self.assertEqual(code, 1, "--upstream is the active context's")

            self.aidw_json(root, "demand", "set", "us-9", "--status", "done", "--json")
            demand_dir = root / "contexts" / "exemplo" / "demandas" / "us-9"
            (demand_dir / "learnings-us-9.md").write_text("- fact\n", encoding="utf-8")
            code, st = wt.aidw_json(root, "status", "--json")
            self.assertTrue(any("us-9" in a and "/aidw:done" in a for a in st["attention"]), st["attention"])
            (kb / "demandas").mkdir(exist_ok=True)
            (kb / "demandas" / "us-9.md").write_text("---\ntipo: demanda\nresumo: x\n---\n", encoding="utf-8")
            code, st = wt.aidw_json(root, "status", "--json")
            self.assertFalse(any("us-9" in a for a in st["attention"]), "harvested: no more warning")

    def test_kb_stamp_records_code_references(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp_path = Path(tmp).resolve()
            root = make_sandbox(tmp_path)
            repo = self.make_repo(tmp_path)
            self.add_system(root, repo)
            source = repo / "src" / "Ação" / "Conta.cs"
            source.parent.mkdir(parents=True)
            source.write_text("class Conta {}\n", encoding="utf-8")
            git(repo, "add", "src")
            git(repo, "commit", "-q", "-m", "add source")
            blob = git(repo, "rev-parse", "main:src/Ação/Conta.cs")
            name = repo.name
            kb = root / "contexts" / "exemplo" / "conhecimento"
            note = kb / "sistemas" / "sistema-a.md"
            expected = f"{name}:src/Ação/Conta.cs#{blob[:12]}"

            code, stamped = self.aidw_json(root, "kb", "stamp", "sistema-a", f"{name}:src/Ação/Conta.cs", "--json")
            self.assertEqual(code, 0, stamped)
            self.assertEqual(stamped["codigo"], [expected])
            text = note.read_text(encoding="utf-8")
            self.assertIn(f'codigo: ["{expected}"]', text)
            self.assertIn("atualizado: 2026-10-07", text)
            self.assertIn("Consome o [[sistema-b]]", text)

            code, alias = self.aidw_json(root, "kb", "stamp", "Protocolo", f"{name}:src/Ação/Conta.cs", "--json")
            self.assertEqual(code, 0, alias)
            self.assertEqual(alias["note"], "solicitacao", "same resolution as kb show")
            self.assertIn(expected, (kb / "conceitos" / "solicitacao.md").read_text(encoding="utf-8"))

            before = note.read_bytes()
            for args, expected_error in (
                (("sistema-a", f"{name}:src/Gone.cs"), "Gone.cs"),
                (("sistema-a", "Absent:src/A.cs"), "Absent"),
                (("missing-note", f"{name}:src/Ação/Conta.cs"), "not found"),
            ):
                with self.subTest(args=args):
                    code, failed = self.aidw_json(root, "kb", "stamp", *args, "--json")
                    self.assertEqual(code, 1)
                    self.assertIn(expected_error, "\n".join(failed["errors"]))
                    self.assertEqual(note.read_bytes(), before, "nothing is written on error")

            out = run_aidw(root, "kb", "stamp", "sistema-a", f"{name}:src/Ação/Conta.cs")
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            self.assertIn("sistemas/sistema-a.md", out.stdout)
            self.assertIn(expected, out.stdout)

    def test_kb_stale_lists_code_notes_out_of_date(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            tmp_path = Path(tmp).resolve()
            root = make_sandbox(tmp_path)
            repo = self.make_repo(tmp_path)
            self.add_system(root, repo)
            source = repo / "src" / "File.cs"
            source.parent.mkdir(parents=True)
            source.write_text("v1\n", encoding="utf-8")
            stable = repo / "src" / "Stable.cs"
            stable.write_text("stable\n", encoding="utf-8")
            git(repo, "add", "src")
            git(repo, "commit", "-q", "-m", "add")
            blob1 = git(repo, "rev-parse", "main:src/File.cs")
            stable_blob = git(repo, "rev-parse", "main:src/Stable.cs")
            name = repo.name
            kb = root / "contexts" / "exemplo" / "conhecimento"

            def note(key: str, updated: str, codigo: str) -> None:
                (kb / "sistemas" / f"{key}.md").write_text(
                    f"---\ntipo: sistema\nresumo: {key}\nfontes: [x]\natualizado: {updated}\n"
                    f'codigo: ["{codigo}"]\n---\n\n# {key}\n', encoding="utf-8")

            note("atual", "2026-12-20", f"{name}:src/Stable.cs#{stable_blob[:12]}")
            note("mudou", "2020-01-01", f"{name}:src/File.cs#{blob1[:12]}")
            note("sumiu", "2020-01-01", f"{name}:src/Gone.cs#0123456789ab")
            note("semhash", "2020-01-01", f"{name}:src/File.cs")
            note("semrepo", "2020-01-01", "Absent:src/File.cs#0123456789ab")
            source.write_text("v2\n", encoding="utf-8")
            git(repo, "commit", "-qam", "change")
            blob2 = git(repo, "rev-parse", "main:src/File.cs")

            code, result = self.aidw_json(root, "kb", "stale", "--json")
            self.assertEqual(code, 0, result)
            self.assertEqual((result["with_code"], result["without_code"]), (5, 4))
            stale = {item["key"]: item for item in result["stale"]}
            self.assertEqual(set(stale), {"mudou", "sumiu"})
            self.assertEqual(stale["mudou"]["ref"], f"{name}:src/File.cs#{blob1[:12]}")
            self.assertEqual((stale["mudou"]["status"], stale["mudou"]["current"]), ("changed", blob2[:12]))
            self.assertIn("changed", stale["mudou"]["reason"])
            self.assertEqual(stale["sumiu"]["status"], "missing")
            self.assertIn("does not exist", stale["sumiu"]["reason"])
            unknown = {item["key"]: item for item in result["unknown"]}
            self.assertEqual(set(unknown), {"semhash", "semrepo"})
            self.assertIn("not stamped", unknown["semhash"]["reason"])
            self.assertIn("repository", unknown["semrepo"]["reason"])

            out = run_aidw(root, "kb", "stale")
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            self.assertIn("sistemas/mudou.md", out.stdout)
            self.assertIn("sistemas/sumiu.md", out.stdout)
            self.assertIn("unknown (2)", out.stdout)
            self.assertNotIn("atual.md", out.stdout)
            self.assertIn("5 note(s) with codigo, 4 without", out.stdout)

    def test_kb_search_partial_text_reports_missing_words(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aidw-test-", ignore_cleanup_errors=True) as tmp:
            root = make_sandbox(Path(tmp).resolve())
            code, result = self.aidw_json(root, "kb", "search", "solicitacao", "palavraausente", "--json")
            self.assertEqual(code, 0, result)
            self.assertTrue(result["hits"])
            self.assertTrue(all(h.get("partial") for h in result["hits"]), result)
            self.assertTrue(all(h["missing"] == ["palavraausente"] for h in result["hits"]), result)
            out = run_aidw(root, "kb", "search", "solicitacao", "palavraausente")
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            lines = out.stdout.splitlines()
            self.assertIn("no note has all the words", lines[1])
            self.assertEqual(out.stdout.count("missing: palavraausente"), len(result["hits"]))
            full = run_aidw(root, "kb", "search", "solicitacao")
            self.assertEqual(full.returncode, 0, full.stdout + full.stderr)
            self.assertNotIn("no note has all the words", full.stdout)
            self.assertNotIn("missing:", full.stdout)


if __name__ == "__main__":
    unittest.main()
