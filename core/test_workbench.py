import os
import unittest
from core.state_io import StateIO
from core.scanner import CodebaseScanner
from core.indexer import CodebaseIndexer
from core.write_gate import WriteGate

class TestLocalCodebaseWorkbench(unittest.TestCase):
    def setUp(self):
        self.test_dir = os.path.abspath("./test_workspace")
        os.makedirs(self.test_dir, exist_ok=True)
        self.state_io = StateIO(self.test_dir)
        self.scanner = CodebaseScanner([self.test_dir], self.state_io)
        self.indexer = CodebaseIndexer(self.state_io)
        self.write_gate = WriteGate(self.state_io)

    def tearDown(self):
        import shutil
        if os.path.exists(self.test_dir):
            shutil.rmtree(self.test_dir)

    def test_scan_and_index(self):
        # Create a dummy file in test workspace
        dummy_file = os.path.join(self.test_dir, "sample.txt")
        with open(dummy_file, "w") as f:
            f.write("Hello workbench!")

        files, coverage = self.scanner.scan_roots()
        self.assertTrue(len(files) >= 1)
        self.assertEqual(coverage[self.test_dir], "complete")

        indexed = self.indexer.index_files(files)
        self.assertEqual(len(indexed), len(files))
        self.assertIsNotNone(indexed[0]["sha256"])

    def test_write_gate_provenance(self):
        target_file = os.path.join(self.test_dir, "protected.txt")
        
        # 1. Write initial content via WriteGate (expected none)
        success, sha1, mtime1 = self.write_gate.safe_write(target_file, "version 1", None, None)
        self.assertTrue(success)

        # 2. Update with correct provenance
        success, sha2, mtime2 = self.write_gate.safe_write(target_file, "version 2", sha1, mtime1)
        self.assertTrue(success)

        # 3. Attempt update with stale/incorrect provenance (should fail closed)
        with self.assertRaises(RuntimeError):
            self.write_gate.safe_write(target_file, "version 3", sha1, mtime1)

if __name__ == "__main__":
    unittest.main()
