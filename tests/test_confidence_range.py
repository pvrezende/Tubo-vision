"""Regressions for the operator's inclusive approval interval (no hardware)."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ai_module"))
from vision.inspection import Inspector, InspectionResult
from services.camera_service import CameraServiceMixin


class ConfidenceRangeTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.inspector = Inspector.__new__(Inspector)
        self.inspector.cfg = SimpleNamespace(
            root_dir=Path(self.directory.name), instance=SimpleNamespace(id="linha_2")
        )
        self.settings = {
            "confidence_ranges_by_model": {
                "2517": {"enabled": True, "min_pct": 50.0, "max_pct": 90.0}
            }
        }

    def save_settings(self):
        folder = self.inspector.cfg.root_dir / "configs"
        folder.mkdir(exist_ok=True)
        (folder / "inspection_settings.json").write_text(json.dumps(self.settings))

    def result(self, approved=False):
        return InspectionResult(
            approved=approved, model_name="2517", best_reference="ref_001.png",
            score_iou=0.82, area_diff_ratio=0.114, hu_distance=0.04,
            match_count=0, inlier_ratio=0.0, reasons=["alinhamento_canonico:0.0"],
            elapsed_ms=1243, evidence_path=None,
        )

    def test_interval_overrides_previous_decision_in_engine_and_ui(self):
        self.save_settings()
        ui = CameraServiceMixin()
        ui._get_confidence_range_settings = lambda model: (True, 50.0, 90.0)
        for pct, expected in [(49.99, False), (50, True), (80, True), (90, True), (90.01, False)]:
            for previous in (False, True):
                with self.subTest(pct=pct, previous=previous):
                    with patch.object(self.inspector, "_rank", return_value=pct / 100):
                        result = self.inspector._apply_saved_confidence_range(self.result(previous))
                    self.assertEqual(result.approved, expected)
                    ui._get_result_confidence_pct = lambda result: pct
                    result = ui._apply_confidence_range_to_result(self.result(previous))
                    self.assertEqual(result.approved, expected)

    def test_bent_tip_overrides_in_range_confidence(self):
        result = self.result(True)
        result.geometry_veto = "2517: ponta torta"
        self.inspector._rank = lambda result: 0.85
        self.assertFalse(self.inspector._apply_saved_confidence_range(result).approved)
        result.approved = True
        ui = object.__new__(CameraServiceMixin)
        self.assertFalse(ui._apply_confidence_range_to_result(result).approved)

    def test_calculated_confidence_passes_saved_59_to_95_interval(self):
        self.settings["confidence_ranges_by_model"]["2517"].update(min_pct=59, max_pct=95)
        self.save_settings()
        result = self.inspector._apply_saved_confidence_range(self.result())
        self.assertAlmostEqual(self.inspector._rank(result) * 100, 81.61)
        self.assertTrue(result.approved)

    def test_reported_81_3_percent_is_approved(self):
        self.settings["confidence_ranges_by_model"]["2517"].update(min_pct=59, max_pct=95)
        self.save_settings()
        with patch.object(self.inspector, "_rank", return_value=0.813):
            result = self.inspector._apply_saved_confidence_range(self.result(False))
        self.assertTrue(result.approved)

    def test_background_evidence_preserves_final_decision_and_reason(self):
        self.save_settings()
        result = self.inspector._apply_saved_confidence_range(self.result(False))
        snapshot = self.inspector._clone_result_for_background(result)
        result.approved = False
        result.reasons.clear()
        lines = self.inspector._build_evidence_info_lines(
            snapshot, snapshot.approved, self.inspector._rank(snapshot), 1.243
        )
        self.assertIn("Resultado: APROVADO", lines)
        self.assertTrue(any("range_modelo_2517:OK" in line for line in lines))

    def test_line_specific_range_precedes_global_model_range(self):
        self.settings["confidence_ranges_by_line_model"] = {
            "linha_2": {"2517": {"enabled": True, "min_pct": 85, "max_pct": 95}}
        }
        self.save_settings()
        result = self.inspector._apply_saved_confidence_range(self.result(True))
        self.assertFalse(result.approved)

    def test_disabled_range_keeps_original_decision(self):
        self.settings["confidence_ranges_by_model"]["2517"]["enabled"] = False
        self.save_settings()
        for previous in (False, True):
            result = self.inspector._apply_saved_confidence_range(self.result(previous))
            self.assertEqual(result.approved, previous)
        ui = CameraServiceMixin()
        ui._get_confidence_range_settings = lambda model: (False, 50.0, 90.0)
        ui._get_result_confidence_pct = lambda result: 80.0
        for previous in (False, True):
            self.assertEqual(ui._apply_confidence_range_to_result(self.result(previous)).approved, previous)

    def test_disabled_line_range_does_not_inherit_enabled_global_range(self):
        self.settings["confidence_ranges_by_line_model"] = {
            "linha_2": {"2517": {"enabled": False, "min_pct": 50, "max_pct": 90}}
        }
        self.save_settings()
        self.assertFalse(self.inspector._apply_saved_confidence_range(self.result(False)).approved)

    def test_evidence_explains_range_instead_of_alignment(self):
        self.save_settings()
        result = self.inspector._apply_saved_confidence_range(self.result())
        reason = self.inspector._main_reason_for_evidence(result.reasons)
        self.assertIn("range_modelo_2517", reason)
        self.assertIn("OK", reason)


if __name__ == "__main__":
    unittest.main()
