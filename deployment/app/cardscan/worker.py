"""Run recognition independently from the Pygame drawing loop."""

from collections import deque
import sys
import threading
import time

from cardscan.camera import diagnostics_enabled


_DIAGNOSTICS_INTERVAL = 5.0
_INITIAL_FRAME_DT = 1.0 / 60.0


class _PinnedFrameSource:
    def __init__(self, source, frame):
        self._source = source
        self._frame = frame
        self._read = False
        self.backend = source.backend

    @property
    def is_open(self):
        return self._source.is_open

    def read(self):
        if self._read:
            return None
        self._read = True
        return self._frame

    def release(self):
        return None


class CardScannerWorker:
    """Process each published camera frame once and publish UI snapshots."""

    def __init__(self, scanner):
        self._scanner = scanner
        self._camera = scanner.cam
        self._stop_event = threading.Event()
        self._snapshot_lock = threading.Lock()
        self._snapshot = {
            "status": "Starting scanner...",
            "saw_frame": False,
            "error": None,
            "stopped": False,
        }
        self._results = deque(maxlen=32)
        self._diagnostics_enabled = diagnostics_enabled()
        self._thread = threading.Thread(
            target=self._run,
            name="HarvestHand-card-scanner",
            daemon=True,
        )

    def start(self):
        self._thread.start()
        return self

    def _record_error(self, exc):
        message = f"Recognition worker failed ({type(exc).__name__}): {exc}"
        print(f"[cardscan] {message}", file=sys.stderr)
        with self._snapshot_lock:
            self._snapshot["error"] = message

    def _publish_update(self, result):
        snapshot = {
            "status": self._scanner.status(),
            "saw_frame": self._scanner.saw_frame,
            "error": None,
            "stopped": False,
        }
        with self._snapshot_lock:
            self._snapshot.update(snapshot)
            if result is not None:
                self._results.append(
                    (result, dict(self._scanner.last_read or {}))
                )

    def _report_diagnostics(
        self,
        camera,
        started_at,
        processed_frames,
        processing_seconds,
        repeated_frames_skipped,
        captured_frames_skipped,
    ):
        if not self._diagnostics_enabled:
            return (
                started_at,
                0,
                0.0,
                0,
                0,
            )
        now = time.monotonic()
        elapsed = now - started_at
        if elapsed < _DIAGNOSTICS_INTERVAL:
            return (
                started_at,
                processed_frames,
                processing_seconds,
                repeated_frames_skipped,
                captured_frames_skipped,
            )

        camera_metrics = camera.diagnostics_snapshot()
        recognition_fps = processed_frames / elapsed
        average_processing_ms = (
            1000.0 * processing_seconds / processed_frames
            if processed_frames
            else 0.0
        )
        print(
            "[camera] "
            f"capture_fps={camera_metrics['capture_fps']:.1f} "
            f"recognition_fps={recognition_fps:.1f} "
            f"preview_fps={camera_metrics['preview_fps']:.1f} "
            f"avg_recognition_ms={average_processing_ms:.1f} "
            f"avg_preview_conversion_ms="
            f"{camera_metrics['preview_conversion_ms_avg']:.1f} "
            f"repeated_frames_skipped={repeated_frames_skipped} "
            f"captured_frames_skipped={captured_frames_skipped}",
            file=sys.stderr,
        )
        return now, 0, 0.0, 0, 0

    def _run(self):
        camera = self._camera
        original_camera = self._scanner.cam
        previous_frame_timestamp = None
        last_sequence = 0
        diagnostics_started = time.monotonic()
        processed_frames = 0
        processing_seconds = 0.0
        repeated_frames_skipped = 0
        captured_frames_skipped = 0
        try:
            if camera is None:
                raise RuntimeError("scanner worker has no open camera")
            while not self._stop_event.is_set():
                has_new_frame = camera.wait_for_new_frame(
                    last_sequence,
                    self._stop_event,
                    timeout=0.1,
                )
                if self._stop_event.is_set():
                    break
                if not has_new_frame:
                    repeated_frames_skipped += 1
                    (
                        diagnostics_started,
                        processed_frames,
                        processing_seconds,
                        repeated_frames_skipped,
                        captured_frames_skipped,
                    ) = self._report_diagnostics(
                        camera,
                        diagnostics_started,
                        processed_frames,
                        processing_seconds,
                        repeated_frames_skipped,
                        captured_frames_skipped,
                    )
                    continue

                started = time.monotonic()
                frame, sequence, frame_timestamp = camera.read_versioned()
                if sequence <= last_sequence:
                    repeated_frames_skipped += 1
                    continue
                captured_frames_skipped += max(
                    0, sequence - last_sequence - 1
                )
                last_sequence = sequence

                if previous_frame_timestamp is None:
                    dt = _INITIAL_FRAME_DT
                else:
                    dt = max(
                        0.000001,
                        frame_timestamp - previous_frame_timestamp,
                    )
                previous_frame_timestamp = frame_timestamp

                self._scanner.cam = _PinnedFrameSource(camera, frame)
                try:
                    result = self._scanner.update(dt)
                finally:
                    self._scanner.cam = original_camera
                processing_seconds += time.monotonic() - started
                processed_frames += 1
                self._publish_update(result)
                (
                    diagnostics_started,
                    processed_frames,
                    processing_seconds,
                    repeated_frames_skipped,
                    captured_frames_skipped,
                ) = self._report_diagnostics(
                    camera,
                    diagnostics_started,
                    processed_frames,
                    processing_seconds,
                    repeated_frames_skipped,
                    captured_frames_skipped,
                )
        except Exception as exc:
            self._record_error(exc)
        finally:
            self._scanner.cam = original_camera
            try:
                self._scanner.cancel()
            except Exception as exc:
                self._record_error(exc)
            with self._snapshot_lock:
                self._snapshot["stopped"] = True

    def snapshot(self):
        with self._snapshot_lock:
            result = dict(self._snapshot)
            result["results"] = list(self._results)
            self._results.clear()
            return result

    def stop(self):
        self._stop_event.set()

    def join(self, timeout=None):
        self._thread.join(timeout)

    def is_alive(self):
        return self._thread.is_alive()
