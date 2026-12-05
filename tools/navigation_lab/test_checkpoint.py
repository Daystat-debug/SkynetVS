"""Public checkpoint card boundary tests, independent of the contents of the working tree."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nav


PIN = "eda802b"


class CheckpointTests(unittest.TestCase):
    def test_accepted_result_and_source(self):
        rows = nav.checkpoint_context(PIN, "core-0.28")
        self.assertIn("Отчёт fc54bcf201e9f6d8c58779ab2124934bf1c6a8c7", rows)
        self.assertIn("Исследованный код 0d7aa6b27696cedaa2708e50c98bba6f16dccbf2", rows)
        self.assertTrue(rows[-1].endswith("tools/eval_real_inquiry.py final verify"))

    def test_unknown_key_reads_only_public_register(self):
        for key in ("core-0.29", "../unknown", "HEAD:unknown"):
            with self.subTest(key=key), patch.object(nav, "git", wraps=nav.git) as git:
                rows = nav.checkpoint_context(PIN, key)
                self.assertEqual(len(rows), 1)
                self.assertIn("неизвестно", rows[0])
                self.assertEqual([c.args[-1] for c in git.call_args_list if c.args[0]=="ls-tree"],
                                 [nav.ACCEPTANCE])
                self.assertFalse(any(key in c.args for c in git.call_args_list))

    def test_no_register_at_historical_version(self):
        with self.assertRaisesRegex(ValueError, "нет разрешённого документа"):
            nav.checkpoint_context("fc54bcf", "core-0.28")

    def test_invalid_snapshot_expression(self):
        with patch.object(nav, "git") as git, self.assertRaises(ValueError):
            nav.checkpoint_context("HEAD:private", "core-0.28")
        git.assert_not_called()

    def test_corrupt_catalog_and_missing_reference(self):
        original = nav.git
        def wrong_identity(*args):
            data = original(*args)
            if args[0]=="ls-tree" and args[-1]==nav.ACCEPTANCE:
                return data.replace(nav.LEGACY_REGISTER.encode(), b"0"*40)
            return data
        with patch.object(nav, "git", wrong_identity), self.assertRaisesRegex(ValueError, "Идентичность"):
            nav.checkpoint_context(PIN, "core-0.28")
        def missing_reference(*args):
            if args[0]=="ls-tree" and args[-1]=="tools/eval_real_inquiry.py":
                return b""
            return original(*args)
        with patch.object(nav, "git", missing_reference), self.assertRaisesRegex(ValueError, "нет разрешённого"):
            nav.checkpoint_context(PIN, "core-0.28")

    def test_owner_and_measurement_citations(self):
        for revision in (PIN, "HEAD"):
            with self.subTest(revision=revision):
                rows = nav.checkpoint_context(revision, "core-0.28")
                self.assertIn("принят как завершённый диагностический эксперимент", rows[0])
                self.assertRegex(rows[0], r"^Решение владельца проекта: .*0\.29.*Core 0\.28 принят")
                self.assertNotIn("README", rows[0])
                refs = [r for r in rows if r.startswith("Источник измерительных результатов:")]
                self.assertEqual(len(refs), 1)
                self.assertIn("docs/maintenance/core_28/README.md:3", refs[0])
                self.assertIn("audited_summary.json", refs[0])
                self.assertFalse(any(r.startswith("Основание:") for r in rows))


class RegisterTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(schema_version=1, checkpoint="core-0.28", decision="accepted_diagnostic",
                        owner_reference="Решение владельца A", report_commit="a"*40, source_commit="b"*40)

    def test_json_lines(self):
        second = dict(self.row, checkpoint="core-0.31", owner_reference="Решение владельца B")
        data = "\r\n".join(map(json.dumps, (self.row, second))) + "\r\n"
        self.assertEqual(nav.read_register(data), {r["checkpoint"]:r for r in (self.row,second)})

    def test_malformed_rows_and_duplicates(self):
        first = json.dumps(self.row)
        for bad in (first, first.replace('"decision":', '"decision":"accepted_diagnostic","decision":'),
                    "null", "[1]", "{", "", json.dumps({"checkpoint":"core-0.31"}),
                    *(json.dumps(dict(self.row, checkpoint="core-0.31") | change) for change in (
                        {"schema_version":True}, {"schema_version":2}, {"checkpoint":"../31"},
                        {"report_commit":"12345"}, {"source_commit":None}, {"decision":"automatic"},
                        {"unexpected":"field"}, {"owner_reference":"\nheader"}, {"owner_reference":" "})),
                    ):
            with self.subTest(row=bad), self.assertRaisesRegex(ValueError, "строка 2"):
                nav.read_register(first + "\n" + bad + "\n")

    def test_select_second_record_and_validate_entire_register_before_answer(self):
        second = dict(self.row, checkpoint="core-0.31", owner_reference="Решение владельца B")
        register = "\n".join(map(json.dumps, (self.row, second))).encode()
        def fake_git(*args):
            if args[0] == "rev-parse":
                return b"c"*40
            if args[0] == "cat-file":
                if args[1] == "-t":
                    return b"commit"
                return register if args[-1] == "d"*40 else b"Example report"
            if args[0] == "ls-tree":
                path = args[-1]
                self.assertIn(path, (nav.ACCEPTANCE,"docs/maintenance/core_31/README.md"))
                oid = ("d" if path == nav.ACCEPTANCE else "e")*40
                return f"100644 blob {oid}\t{path}\0".encode()
            self.assertEqual(args[0], "merge-base")
            return b""
        with patch.object(nav, "git", fake_git), patch.object(nav, "REVIEWED_REGISTERS", {"d"*40}):
            self.assertIn("Решение владельца B — Core 0.31 принят",
                          nav.checkpoint_context("HEAD", "core-0.31")[0])
            register += b"\n" + json.dumps(self.row).encode()
            with self.assertRaisesRegex(ValueError, "повторяющийся checkpoint"):
                nav.checkpoint_context("HEAD", "core-0.31")


class TopicSnapshotTests(unittest.TestCase):
    def test_menu_topic_and_task_ignore_dirty_and_other_revision(self):
        script = Path(nav.__file__).resolve()
        with tempfile.TemporaryDirectory(prefix="sk-topics-") as temp:
            root = Path(temp)
            folder = root/"tools/navigation_lab"
            folder.mkdir(parents=True)
            local_script = folder/"nav.py"
            local_script.write_bytes(script.read_bytes())
            def git(*args):
                return subprocess.check_output(["git","-c","user.name=Fixture","-c","user.email=fixture@example.invalid",
                                                "-c","commit.gpgSign=false",*args],cwd=root).decode().strip()
            git("init","-q")
            catalog = folder/"topics.json"
            def install(key):
                path = key+".py"
                (root/path).touch()
                catalog.write_text(json.dumps({key:dict(task=key,entry=path,boundary=path,check=path)}), "utf-8")
            revisions = {}
            for key in ("alpha","bravo"):
                install(key)
                git("add","--",key+".py","tools/navigation_lab/topics.json")
                git("commit","-qm",key)
                revisions[key] = git("rev-parse","HEAD")
            install("dirty")
            for key,rev in revisions.items():
                def cli(*args):
                    return subprocess.check_output([sys.executable,"-I","-S","-B",str(local_script),
                                                    "--snapshot",rev,*args],cwd=root).decode()
                with self.subTest(snapshot=key):
                    self.assertEqual(cli("topic").splitlines(), ["snapshot "+rev,key+"  "+key])
                    self.assertIn("entry: "+key+".py",cli("topic",key))
                    self.assertIn("topic "+key,cli("task",key))
                    self.assertIn("Нет совпадений",cli("task","dirty"))


if __name__=="__main__":
    unittest.main()
