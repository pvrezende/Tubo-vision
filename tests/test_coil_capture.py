import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ai_module"))
from vision.coil_capture import coil_angle, edge_quality, capture_angle
from vision.inspection import Inspector, crosses_coil_center
from types import SimpleNamespace


class CoilCaptureTests(unittest.TestCase):
    def setUp(self):
        self.mask = np.zeros((240, 240), np.uint8)
        cv2.circle(self.mask, (120, 120), 50, 255, -1)
        for y in (74, 166):
            cv2.line(self.mask, (120, y), (202, y), 255, 5)

    def test_isolation(self):
        contour = cv2.findContours(self.mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0][0]
        for model in ("2516", "2518", "novo"):
            self.assertLess(abs(capture_angle(contour, 90, model)), 5)
        self.assertEqual(capture_angle(contour, 90, "2517"), 90)

    def test_hu_noise_all_lines_and_models(self):
        ins = object.__new__(Inspector)
        shape = self.mask.copy()
        cv2.line(shape, (202, 74), (209, 74), 255, 5)
        def compare(line, model):
            ins.cfg = SimpleNamespace(instance=SimpleNamespace(line_number=line))
            return ins._best_normalized_match({"norm": shape}, {"norm": cv2.flip(shape, 0)}, model)["hu"]
        for line in (1, 2):
            for model in ("2516", "2517", "novo"):
                self.assertLess(compare(line, model), 0.01)

    def test_exact_hu_and_missing_measurement(self):
        ins = object.__new__(Inspector)
        result = SimpleNamespace(score_iou=0.8, area_diff_ratio=0.2, reasons=[],
                                 hu_distance=0.0, inlier_ratio=0.0)
        exact = ins._rank(result)
        result.hu_distance = None
        self.assertAlmostEqual(exact - ins._rank(result), 0.10)

    def test_2517(self):
        image = np.zeros((240,240,3), np.uint8)
        cv2.circle(image,(120,120),50,(180,180,180),3)
        self.assertFalse(crosses_coil_center(image, self.mask))
        cv2.line(image,(120,75),(120,165),(190,190,190),3)
        self.assertTrue(crosses_coil_center(image, self.mask))

    def test_focus(self):
        image = cv2.cvtColor(self.mask, cv2.COLOR_GRAY2BGR)
        blurred = cv2.GaussianBlur(image, (15, 15), 4)
        self.assertGreater(edge_quality(image, self.mask), edge_quality(blurred, self.mask))

    def test_rotation(self):
        for angle in range(360):
            matrix = cv2.getRotationMatrix2D((120, 120), angle, 1)
            mask = cv2.warpAffine(self.mask, matrix, (240, 240), flags=cv2.INTER_NEAREST)
            contour = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0][0]
            detected = coil_angle(contour, float("nan"))
            self.assertLess(abs((detected + angle + 180) % 360 - 180), 5, angle)
