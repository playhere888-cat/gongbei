import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dt import store

class TestPrune(unittest.TestCase):
    def test_boundary(self):
        with tempfile.TemporaryDirectory() as td:
            old = store.SNAP_DIR
            store.SNAP_DIR = td
            try:
                for d in ("2025-12-22", "2025-12-23", "2026-12-23"):
                    open(os.path.join(td, f"{d}.json.gz"), "wb").close()
                open(os.path.join(td, "bad.json.gz"), "wb").close()
                n = store.prune_old("2026-12-23", 365)
                self.assertEqual(n, 1)
                self.assertEqual(sorted(os.listdir(td)),
                                 ["2025-12-23.json.gz", "2026-12-23.json.gz", "bad.json.gz"])
            finally:
                store.SNAP_DIR = old
