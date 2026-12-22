import os
import threading
import time
import unittest
from contextlib import redirect_stderr
from io import StringIO
from unittest.mock import patch

import pygame
import cardscan.worker as worker_module
from cardscan.scanner import ScanResult
from cardscan.worker import CardScannerWorker
from popups import scan_popup


class _SequencedCamera:
    backend = "test"
    is_open = True

    def __init__(self):
        self._condition = threading.Condition()
        self._sequence = 0
        self._timestamp = 0.0
        self._frame = None

    def publish(self, timestamp):
        with self._condition:
            self._sequence += 1
            self._timestamp = timestamp
            self._frame = object()
            self._condition.notify_all()

    def wait_for_new_frame(self, after_sequence, stop_event, timeout=0.1):
        with self._condition:
            self._condition.wait_for(
                lambda: self._sequence > after_sequence or stop_event.is_set(),
                timeout,
            )
            return self._sequence > after_sequence and not stop_event.is_set()

    def read_versioned(self):
        with self._condition:
            return self._frame, self._sequence, self._timestamp

    def diagnostics_snapshot(self):
        return {
            "capture_fps": 0.0,
            "preview_fps": 0.0,
            "preview_conversion_ms_avg": 0.0,
        }


class _Scanner:
    def __init__(self, camera, block_update=False, fail_update=False):
        self.cam = camera
        self.block_update = block_update
        self.fail_update = fail_update
        self.update_started = threading.Event()
        self.allow_update_to_finish = threading.Event()
        self.cancelled = threading.Event()
        self.update_condition = threading.Condition()
        self.update_dts = []
        self.saw_frame = False
        self.last_read = {"slug": "water"}

    def update(self, dt):
        if self.fail_update:
            raise RuntimeError("recognition failed")
        frame = self.cam.read()
        with self.update_condition:
            self.update_dts.append(dt)
            self.saw_frame = frame is not None
            self.update_condition.notify_all()
        self.update_started.set()
        if self.block_update:
            self.allow_update_to_finish.wait(2)
        return ScanResult(ScanResult.MATCH, "water", "water", 0.9)

    def status(self):
        return "reading water"

    def cancel(self):
        self.cancelled.set()

    def wait_for_updates(self, count, timeout=1):
        with self.update_condition:
            return self.update_condition.wait_for(
                lambda: len(self.update_dts) >= count,
                timeout,
            )


class ScannerWorkerTests(unittest.TestCase):
    def test_only_new_sequences_are_processed_and_dt_uses_capture_timestamps(self):
        camera = _SequencedCamera()
        scanner = _Scanner(camera)
        worker = CardScannerWorker(scanner).start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(worker.stop)

        camera.publish(100.0)
        self.assertTrue(scanner.wait_for_updates(1))
        time.sleep(0.03)
        self.assertEqual(len(scanner.update_dts), 1)

        camera.publish(102.5)
        self.assertTrue(scanner.wait_for_updates(2))
        self.assertAlmostEqual(scanner.update_dts[1], 2.5)

        worker.stop()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(scanner.update_dts), 2)

    def test_slow_recognition_does_not_block_ui_snapshot_and_cleans_up(self):
        camera = _SequencedCamera()
        scanner = _Scanner(camera, block_update=True)
        worker = CardScannerWorker(scanner).start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(worker.stop)
        self.addCleanup(scanner.allow_update_to_finish.set)

        camera.publish(100.0)
        self.assertTrue(scanner.update_started.wait(1))
        snapshot = worker.snapshot()
        self.assertEqual(snapshot["status"], "Starting scanner...")
        self.assertFalse(snapshot["stopped"])

        worker.stop()
        scanner.allow_update_to_finish.set()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertTrue(scanner.cancelled.is_set())
        result, read = worker.snapshot()["results"][0]
        self.assertEqual(result.status, ScanResult.MATCH)
        self.assertEqual(read["slug"], "water")

    def test_worker_errors_are_available_to_the_ui(self):
        camera = _SequencedCamera()
        scanner = _Scanner(camera, fail_update=True)
        worker = CardScannerWorker(scanner).start()
        camera.publish(100.0)
        worker.join(2)

        snapshot = worker.snapshot()
        self.assertIn("recognition failed", snapshot["error"])
        self.assertTrue(snapshot["stopped"])
        self.assertTrue(scanner.cancelled.is_set())

    def test_optional_diagnostics_report_metrics_without_flooding(self):
        camera = _SequencedCamera()
        scanner = _Scanner(camera)
        with patch.dict(os.environ, {"HARVESTHAND_CAMERA_DIAGNOSTICS": "1"}):
            worker = CardScannerWorker(scanner)

        with patch.object(worker_module, "_DIAGNOSTICS_INTERVAL", 5.0):
            output = StringIO()
            with redirect_stderr(output):
                report_state = worker._report_diagnostics(
                    camera,
                    time.monotonic() - 6,
                    30,
                    1.5,
                    2,
                    4,
                )
                worker._report_diagnostics(
                    camera,
                    *report_state,
                )

        report = output.getvalue()
        self.assertIn("capture_fps=", report)
        self.assertIn("recognition_fps=", report)
        self.assertIn("preview_fps=", report)
        self.assertIn("avg_recognition_ms=", report)
        self.assertIn("avg_preview_conversion_ms=", report)
        self.assertIn("repeated_frames_skipped=2", report)
        self.assertIn("captured_frames_skipped=4", report)
        self.assertEqual(report.count("[camera]"), 1)

    def test_scan_popup_refreshes_preview_without_running_recognition(self):
        pygame.font.init()

        class UiScanner:
            cam = None

            def update(self, _dt):
                raise AssertionError("recognition must stay on the worker")

            def cancel(self):
                pass

        class SnapshotRunner:
            def snapshot(self):
                return {
                    "status": "waiting for water",
                    "saw_frame": True,
                    "error": None,
                    "stopped": False,
                    "results": [],
                }

        class PreviewCamera:
            preview_sequence = 1

            def __init__(self):
                self.read_count = 0

            def read_preview(self):
                self.read_count += 1
                return pygame.Surface((320, 180))

        state_names = (
            "_W", "_H", "_panel", "_overlay", "_preview_rect",
            "_question_rect", "_close_rect", "_close_hit_rect", "_retry_rect",
            "_scanner", "_runner", "_start_requested", "_preview_camera",
            "_preview_frame", "_preview_source_sequence", "_preview_image_rect",
            "_guide_rect", "_last_preview_ticks", "_card_name", "_question",
            "_error", "_status", "_retry_enabled", "_pending_match_at",
        )
        previous = {name: getattr(scan_popup, name) for name in state_names}

        def restore_popup_state():
            for name, value in previous.items():
                setattr(scan_popup, name, value)

        self.addCleanup(restore_popup_state)
        scan_popup._runner = None
        scan_popup._scanner = None

        scanner = UiScanner()
        preview_camera = PreviewCamera()
        with patch.object(scan_popup, "CardScanner", return_value=scanner):
            scan_popup.init(800, 480)
            overlay = scan_popup._overlay
            scan_popup.init(800, 480)
        self.assertIs(scan_popup._overlay, overlay)
        scan_popup._runner = SnapshotRunner()
        scan_popup._preview_camera = preview_camera
        scan_popup._card_name = "Water"
        scan_popup._question = "Show the water card."
        scan_popup._error = ""
        scan_popup._status = "Scanning"
        scan_popup._retry_enabled = False
        scan_popup._pending_match_at = 0
        scan_popup._last_preview_ticks = 0

        with patch.object(
            scan_popup.base,
            "fit_surface",
            wraps=scan_popup.base.fit_surface,
        ) as fit_surface, patch.object(
            pygame.time, "get_ticks", side_effect=(100, 100, 140, 140)
        ):
            scan_popup.draw(pygame.Surface((800, 480)))
            fitted_preview = scan_popup._preview_frame
            scan_popup.draw(pygame.Surface((800, 480)))

        self.assertEqual(preview_camera.read_count, 2)
        self.assertIsNotNone(scan_popup._preview_frame)
        self.assertIs(scan_popup._preview_frame, fitted_preview)
        fit_surface.assert_called_once()


if __name__ == "__main__":
    unittest.main()
