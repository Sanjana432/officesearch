import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from searchcore import connect, document_count, get_document, index_directory, search, verify_index


ROOT = Path(__file__).resolve().parents[1]


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.TemporaryDirectory(prefix="officesearch-check-")
        self.addCleanup(self.workspace.cleanup)
        self.source = Path(self.workspace.name) / "library"
        self.source.mkdir()
        self.database = Path(self.workspace.name) / "search.db"
        self.connection = connect(self.database)
        self.addCleanup(self.connection.close)

    def write(self, relative_path, text):
        path = self.source / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def ingest(self):
        return index_directory(self.connection, self.source)

    def query(self, text, limit=12):
        return search(self.connection, text, limit)["results"]

    def test_term_search_includes_scattered_words_but_phrase_requires_adjacency(self):
        self.write("vpn/start.md", "# VPN setup\n\nHow to request access to the remote network.")
        self.write("approvals.md", "# Approval queue\n\nA request needs two signoffs before access is granted.")
        self.write("working.txt", "Troubleshoot a printer that says it has no toner.")
        first_index = self.ingest()
        self.assertEqual(first_index["added"], 3)
        self.assertEqual(document_count(self.connection), 3)

        ordinary = self.query("request access")
        self.assertEqual({result["title"] for result in ordinary}, {"VPN setup", "Approval queue"})
        phrase = self.query('"request access"')
        self.assertEqual([result["title"] for result in phrase], ["VPN setup"])
        self.assertIn("request access", "".join(fragment["text"] for fragment in phrase[0]["snippet"]).lower())
        self.assertTrue(any(fragment["marked"] for fragment in phrase[0]["snippet"]))

    def test_bm25_prefers_title_match_over_body_only_match(self):
        self.write("title.md", "# Zebralight settings\n\nStandard remote start instructions.")
        self.write("body.md", "# Power settings\n\nZebralight remote start instructions.")
        self.ingest()
        result = self.query("ZEBRALIGHT")
        self.assertEqual([hit["title"] for hit in result], ["Zebralight settings", "Power settings"])
        self.assertLess(result[0]["score"], result[1]["score"])
        self.assertEqual([hit["title"] for hit in self.query("zebralight", 1)], ["Zebralight settings"])

    def test_incremental_ingestion_updates_and_removes_existing_rows(self):
        keep = self.write("handbook.md", "# Handbook\n\nRemote start uses the blue toggle.")
        remove = self.write("printer.md", "# Printer setup\n\nSelect the old fleet printer.")
        self.write("faq.txt", "An unchanged laptop guide.")
        self.assertEqual(self.ingest(), {"added": 3, "updated": 0, "unchanged": 0, "removed": 0, "documents": 3})
        handbook = self.query("blue")[0]
        printer = self.query("fleet")[0]

        keep.write_text("# Revised handbook\n\nRemote start uses the yellow toggle.", encoding="utf-8")
        remove.unlink()
        self.write("new.md", "# New note\n\nReset the orange PIN.")
        self.assertEqual(self.ingest(), {"added": 1, "updated": 1, "unchanged": 1, "removed": 1, "documents": 3})
        self.assertEqual(self.ingest(), {"added": 0, "updated": 0, "unchanged": 3, "removed": 0, "documents": 3})
        self.assertEqual(self.query("blue"), [])
        self.assertEqual(self.query("fleet"), [])
        self.assertEqual(self.query("yellow")[0]["id"], handbook["id"])
        self.assertEqual(get_document(self.connection, handbook["id"])["title"], "Revised handbook")
        self.assertIsNone(get_document(self.connection, printer["id"]))

        reader = connect(self.database, read_only=True)
        try:
            self.assertEqual(search(reader, "orange")["results"][0]["title"], "New note")
            self.assertEqual(document_count(reader), 3)
        finally:
            reader.close()

    def test_public_cli_indexes_and_searches_persisted_documents(self):
        self.write("minutes.md", "# Finance minutes\n\nThe planning meeting moved to Friday morning.")
        self.connection.close()

        def run(*arguments):
            completed = subprocess.run(
                [sys.executable, str(ROOT / "app.py"), *arguments],
                capture_output=True, text=True, encoding="utf-8", cwd=ROOT, timeout=15,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            return json.loads(completed.stdout)

        insertion = run("index", "--db", str(self.database), "--source", str(self.source))
        self.assertEqual(insertion["documents"], 1)
        self.assertEqual(run("verify", "--db", str(self.database)), {"documents": 1, "consistent": True})
        result = run("search", "--db", str(self.database), '"Friday morning"')
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["results"][0]["title"], "Finance minutes")

    def test_malformed_phrase_and_invalid_limit_are_rejected(self):
        self.write("guide.md", "# Recovery guide\n\nKeep a recovery code.")
        self.ingest()
        with self.assertRaises(ValueError):
            self.query('"recovery code')
        with self.assertRaises(ValueError):
            self.query("recovery", limit=0)

    def test_reindex_with_an_invalid_document_preserves_previous_corpus(self):
        guide = self.write("guide.md", "# Recovery guide\n\nKeep a recovery code.")
        self.ingest()
        guide.write_text("# Replacement guide\n\nArchive the token.", encoding="utf-8")
        (self.source / "invalid.md").write_bytes(b"\xff")
        with self.assertRaises(ValueError):
            self.ingest()
        self.assertEqual([hit["title"] for hit in self.query("recovery")], ["Recovery guide"])
        self.assertEqual(document_count(self.connection), 1)

    def test_verify_detects_document_and_posting_mismatch(self):
        self.write("guide.md", "# Recovery guide\n\nKeep a recovery code.")
        self.ingest()
        self.assertEqual(verify_index(self.connection), {"documents": 1, "consistent": True})
        # Model a faulty import that updates content with its indexing trigger absent.
        with self.connection:
            self.connection.execute("DROP TRIGGER document_update")
            self.connection.execute("UPDATE documents SET body='Replaced content without indexing'")
        before = self.database.read_bytes()
        with self.assertRaises(sqlite3.DatabaseError):
            verify_index(self.connection)
        self.assertEqual(self.database.read_bytes(), before)

    def test_open_existing_index_does_not_create_a_database(self):
        absent = self.database.with_name("absent.sqlite")
        with self.assertRaises(sqlite3.OperationalError):
            connect(absent, must_exist=True)
        self.assertFalse(absent.exists())


if __name__ == "__main__":
    unittest.main()
