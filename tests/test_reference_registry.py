import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import numpy as np

from ai_module.vision.model_registry import ModelRegistry


class ReferenceRegistryTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cfg = SimpleNamespace(root_dir=Path(temp.name),
                                   runtime=SimpleNamespace(last_model_file="last.json"))
        self.registry = ModelRegistry(self.cfg)
        self.folder = self.registry.create_model("X")
        self.meta = self.folder / "metadata.json"
        self.frame = np.zeros((20, 20, 3), np.uint8)

    def test_gap_and_removal(self):
        first = self.registry.save_reference("X", self.frame)
        old = first.with_name("ref_003.png")
        old.write_bytes(first.read_bytes())
        before = old.read_bytes()
        new = self.registry.save_reference("X", self.frame + 100)
        self.assertEqual(new.name, "ref_004.png")
        self.assertEqual(old.read_bytes(), before)
        self.assertEqual(json.loads(self.meta.read_text())["reference_count"], 3)
        first.unlink()
        self.assertEqual(len(self.registry.get_references("X")), 2)
        self.assertEqual(json.loads(self.meta.read_text())["reference_count"], 2)
        old.unlink()
        new.unlink()
        self.registry.list_models()
        self.assertEqual(json.loads(self.meta.read_text())["reference_count"], 0)

    def test_catalog_preserves_fields(self):
        (self.folder.parent / ".keep").mkdir()
        self.meta.write_text('{"reference_count":31,"custom":42}')
        self.assertEqual(self.registry.list_models(), ["X"])
        data = json.loads(self.meta.read_text())
        self.assertEqual(data["custom"], 42)
        self.assertEqual(data["reference_count"], 0)
        before = self.meta.stat().st_mtime_ns
        self.registry.list_models()
        self.assertEqual(self.meta.stat().st_mtime_ns, before)

    def test_invalid_metadata_preserved(self):
        self.meta.write_text("{")
        with self.assertLogs(level="ERROR"):
            self.registry.get_references("X")
        self.assertEqual(self.meta.read_text(), "{")
