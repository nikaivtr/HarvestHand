import sys
import time
import types
import unittest
from unittest.mock import patch

import pygame

from cardscan.camera import OpenCVCamera, RaspberryPiCamera


class _Frame:
    def __init__(self, height=2, width=3):
        self.shape = (height, width, 3)
        self.data = bytearray(height * width * 3)

    def tobytes(self):
        return bytes(self.data)


class _Capture:
    def __init__(self):
        self.properties = {}
        self.released = False
        self.return_frame = True
        self.frame = _Frame()

    def isOpened(self):
        return True

    def set(self, property_id, value):
        self.properties[property_id] = value
        return True

    def get(self, property_id):
        return self.properties.get(property_id, 0)

    def read(self):
        time.sleep(0.002)
        if self.released or not self.return_frame:
            return False, None
        return True, self.frame

    def release(self):
        self.released = True


class _Cv2:
    class error(Exception):
        pass

    CAP_PROP_AUTOFOCUS = 1
    CAP_PROP_FRAME_WIDTH = 2
    CAP_PROP_FRAME_HEIGHT = 3
    CAP_PROP_FPS = 4
    CAP_PROP_BUFFERSIZE = 5
    COLOR_BGR2RGB = 6
    INTER_AREA = 7

    def __init__(self):
        self.capture = _Capture()
        self.last_resize = None

    def VideoCapture(self, _device):
        return self.capture

    @staticmethod
    def cvtColor(frame, _conversion):
        return frame

    def resize(self, frame, size, interpolation=None):
        self.last_resize = (frame, size, interpolation)
        return _Frame(size[1], size[0])


class CameraCaptureTests(unittest.TestCase):
    def test_camera_requests_60_fps_and_reads_latest_frame_without_blocking(self):
        pygame.init()
        cv2 = _Cv2()
        with patch.dict(sys.modules, {"cv2": cv2}):
            camera = OpenCVCamera().open()
            try:
                self.assertEqual(cv2.capture.properties[cv2.CAP_PROP_FPS], 60)
                self.assertEqual(cv2.capture.properties[cv2.CAP_PROP_BUFFERSIZE], 1)
                frame = None
                deadline = time.monotonic() + 1
                while frame is None and time.monotonic() < deadline:
                    frame = camera.read()
                    time.sleep(0.005)
                self.assertIsNotNone(frame)
                self.assertEqual(frame.get_size(), (3, 2))
                self.assertGreater(camera.latest_frame_sequence, 0)
                versioned_frame, sequence, timestamp = camera.read_versioned()
                self.assertEqual(versioned_frame.get_size(), (3, 2))
                self.assertEqual(camera.last_read_sequence, sequence)
                self.assertGreater(timestamp, 0)
                cv2.capture.return_frame = False
                deadline = time.monotonic() + 1
                while frame is not None and time.monotonic() < deadline:
                    frame = camera.read()
                    time.sleep(0.005)
                self.assertIsNone(frame)
            finally:
                camera.release()
        self.assertTrue(cv2.capture.released)

    def test_preview_downscales_without_changing_full_resolution_scan_reads(self):
        pygame.init()
        cv2 = _Cv2()
        camera = OpenCVCamera()
        camera._cv2 = cv2
        camera._cap = object()
        camera._latest_frame = _Frame(720, 1280)
        camera._frame_sequence = 1
        camera._diagnostics_enabled = True

        preview = camera.read_preview()
        cached_preview = camera.read_preview()
        full_frame = camera.read()

        self.assertEqual(preview.get_size(), (640, 360))
        self.assertIs(cached_preview, preview)
        self.assertEqual(full_frame.get_size(), (1280, 720))
        self.assertEqual(cv2.last_resize[1], (640, 360))
        self.assertEqual(cv2.last_resize[2], cv2.INTER_AREA)
        metrics = camera.diagnostics_snapshot()
        self.assertEqual(metrics["preview_conversions"], 1)
        self.assertEqual(metrics["preview_cache_hits"], 1)
        camera._publish_frame(_Frame(720, 1280))
        updated_preview = camera.read_preview()
        self.assertIsNot(updated_preview, preview)
        self.assertEqual(camera.preview_sequence, 2)
        self.assertEqual(
            camera.diagnostics_snapshot()["preview_conversions"], 2
        )

    def test_picamera_capture_publishes_sequenced_frames_and_joins_cleanly(self):
        pygame.init()

        class FakePicamera:
            def __init__(self, camera_num=0):
                self.closed = False
                self.active_captures = 0

            def create_video_configuration(self, **kwargs):
                self.configuration = kwargs
                return kwargs

            def configure(self, configuration):
                self.configuration = configuration

            def start(self):
                pass

            def capture_array(self, _stream):
                self.active_captures += 1
                time.sleep(0.002)
                self.active_captures -= 1
                return _Frame(480, 640)

            def stop(self):
                self.assert_capture_idle()

            def close(self):
                self.assert_capture_idle()
                self.closed = True

            def assert_capture_idle(self):
                if self.active_captures:
                    raise AssertionError("camera closed during capture")

        picamera2_module = types.ModuleType("picamera2")
        picamera2_module.Picamera2 = FakePicamera
        cv2 = _Cv2()
        with patch.dict(
            sys.modules,
            {"picamera2": picamera2_module, "cv2": cv2},
        ):
            camera = RaspberryPiCamera().open()
            deadline = time.monotonic() + 1
            while camera.latest_frame_sequence == 0 and time.monotonic() < deadline:
                time.sleep(0.005)
            self.assertGreater(camera.latest_frame_sequence, 0)
            preview = camera.read_preview()
            self.assertLessEqual(preview.get_width(), 640)
            self.assertLessEqual(preview.get_height(), 360)
            camera_instance = camera._camera
            camera.release()

        self.assertTrue(camera_instance.closed)
        self.assertIsNone(camera._capture_thread)


if __name__ == "__main__":
    unittest.main()
