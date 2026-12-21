import sys
import time
import unittest
from unittest.mock import patch

import pygame

from cardscan.camera import OpenCVCamera


class _Frame:
    shape = (2, 3, 3)

    @staticmethod
    def tobytes():
        return bytes(18)


class _Capture:
    def __init__(self):
        self.properties = {}
        self.released = False
        self.return_frame = True

    def isOpened(self):
        return True

    def set(self, property_id, value):
        self.properties[property_id] = value
        return True

    def get(self, property_id):
        return self.properties.get(property_id, 0)

    def read(self):
        if self.released or not self.return_frame:
            return False, None
        return True, _Frame()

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

    def __init__(self):
        self.capture = _Capture()

    def VideoCapture(self, _device):
        return self.capture

    @staticmethod
    def cvtColor(frame, _conversion):
        return frame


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
                cv2.capture.return_frame = False
                deadline = time.monotonic() + 1
                while frame is not None and time.monotonic() < deadline:
                    frame = camera.read()
                    time.sleep(0.005)
                self.assertIsNone(frame)
            finally:
                camera.release()
        self.assertTrue(cv2.capture.released)


if __name__ == "__main__":
    unittest.main()
