# ============================================================
#  Camera Sources
#
#  Everything the scanner needs from a lens, behind one tiny
#  interface, so the recognition code never knows or cares what
#  it is looking at:
#
#      src = open_camera()
#      frame = src.read()        # -> pygame.Surface, or None
#      src.release()
#
#  Three sources are provided:
#
#    OpenCVCamera   a real USB/CSI camera via OpenCV (Raspberry Pi)
#    FolderCamera   replays a folder of JPEGs, so the whole
#                   pipeline can be developed and tested on a
#                   laptop with no camera attached
#    NullCamera     always returns None (headless CI, tests)

# read() remains full-resolution for recognition; read_preview() is
# capped at 640x360 for display.
#
#  OpenCV is imported lazily and only inside open(). A machine
#  without cv2 installed still runs the game and still trains a
#  model - it simply cannot read a live camera.
# ============================================================

import os
import sys
import threading

import pygame


DEFAULT_WIDTH = 1280
DEFAULT_HEIGHT = 720
TARGET_FPS = 60
PREVIEW_MAX_WIDTH = 640
PREVIEW_MAX_HEIGHT = 360


class CameraError(Exception):
    """Raised when a camera source cannot be opened."""


class _Base:
    """Common surface, so all sources are interchangeable."""

    def read(self):
        raise NotImplementedError

    def read_preview(self):
        return self.read()

    def release(self):
        pass

    @property
    def is_open(self):
        return False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.release()
        return False


# ── OpenCV ──────────────────────────────────────────────────

class OpenCVCamera(_Base):
    """A live camera through OpenCV.

    The frame is handed to pygame without any numpy work on our
    side: cv2 gives a BGR buffer, we ask cv2 to convert it to RGB
    and hand over the raw bytes, and pygame wraps them in a
    Surface.
    """

    backend = "opencv"

    def __init__(self, device=0, width=None, height=None, focus=None):
        if (width is None) != (height is None):
            raise ValueError("width and height must be set together")
        if width is not None and height is not None and (width < 1 or height < 1):
            raise ValueError("width and height must be positive")
        self.device = device
        self.width  = width
        self.height = height
        self.resolution = None
        self.autofocus_enabled = False
        # focus=None keeps the camera's autofocus. Many webcams use
        # FACE-priority autofocus and leave a held-up card blurry; set a
        # number (try 20-60; the range is driver-specific, often 0-255)
        # to switch autofocus off and lock the lens at that distance.
        self.focus = focus
        self.focus_locked = False
        self._cv2   = None
        self._cap   = None
        self._stop_event = threading.Event()
        self._frame_lock = threading.Lock()
        self._capture_thread = None
        self._latest_frame = None
        self._read_error = None
        self.actual_fps = 0.0

    def open(self):
        try:
            import cv2
        except ImportError as exc:
            raise CameraError(
                "OpenCV is not installed. On the Raspberry Pi run:\n"
                "    pip install opencv-python-headless"
            ) from exc

        try:
            cap = cv2.VideoCapture(self.device)
        except cv2.error as exc:
            raise CameraError(
                f"could not initialize camera {self.device}: {exc}"
            ) from exc
        if not cap.isOpened():
            cap.release()
            raise CameraError(
                f"could not open camera {self.device} - check that the camera "
                "is enabled, its driver is active, and the current user can "
                "access the device"
            )
        try:
            if self.focus is None:
                self.autofocus_enabled = bool(cap.set(cv2.CAP_PROP_AUTOFOCUS, 1))
            else:
                cap.set(cv2.CAP_PROP_AUTOFOCUS, 0)
                self.focus_locked = bool(
                    cap.set(cv2.CAP_PROP_FOCUS, float(self.focus)))
                self.autofocus_enabled = False
        except cv2.error:
            self.autofocus_enabled = False
        want_w = self.width if self.width is not None else DEFAULT_WIDTH
        want_h = self.height if self.height is not None else DEFAULT_HEIGHT
        try:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, want_w)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, want_h)
        except cv2.error:
            pass
        try:
            if not cap.set(cv2.CAP_PROP_FPS, TARGET_FPS):
                cap.set(cv2.CAP_PROP_FPS, 30)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            self.actual_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
        except cv2.error:
            self.actual_fps = 0.0

        self._cv2 = cv2
        self._cap = cap
        self._stop_event.clear()
        self._capture_thread = threading.Thread(
            target=self._capture_frames,
            name=f"HarvestHand-camera-{self.device}",
            daemon=True,
        )
        self._capture_thread.start()
        return self

    def _capture_frames(self):
        capture = self._cap
        while not self._stop_event.is_set():
            try:
                ok, frame = capture.read()
            except self._cv2.error as exc:
                with self._frame_lock:
                    self._latest_frame = None
                    self._read_error = str(exc)
                return
            if not ok or frame is None:
                with self._frame_lock:
                    self._latest_frame = None
                self._stop_event.wait(0.01)
                continue
            with self._frame_lock:
                self._latest_frame = frame

    def read(self):
        """Grab one frame as a pygame.Surface, or None."""
        if self._cap is None:
            return None
        with self._frame_lock:
            frame = self._latest_frame
            error = self._read_error
        if error:
            raise CameraError(
                f"camera {self.device} failed while reading a frame: {error}"
            )
        if frame is None:
            return None
        try:
            surface = _frame_to_surface(self._cv2, frame)
        except self._cv2.error as exc:
            raise CameraError(
                f"camera {self.device} failed while converting a frame: {exc}"
            ) from exc
        self.resolution = surface.get_size()
        return surface

    def read_preview(self):
        """Return a downscaled frame for display without changing scanner input."""
        if self._cap is None:
            return None
        with self._frame_lock:
            frame = self._latest_frame
            error = self._read_error
        if error:
            raise CameraError(
                f"camera {self.device} failed while reading a preview frame: {error}"
            )
        if frame is None:
            return None
        try:
            return _preview_frame_to_surface(self._cv2, frame)
        except self._cv2.error as exc:
            raise CameraError(
                f"camera {self.device} failed while converting a preview frame: {exc}"
            ) from exc

    def release(self):
        self._stop_event.set()
        if self._cap is not None:
            self._cap.release()
            self._cap = None
        if self._capture_thread is not None:
            self._capture_thread.join(timeout=1.0)
            self._capture_thread = None
        with self._frame_lock:
            self._latest_frame = None
            self._read_error = None
        self.resolution = None

    @property
    def is_open(self):
        return self._cap is not None


class RaspberryPiCamera(_Base):
    """Capture a CSI camera through Raspberry Pi's supported Picamera2 stack."""

    backend = "picamera2"

    def __init__(self, device=0, width=None, height=None):
        self.device = device
        self.width = width or DEFAULT_WIDTH
        self.height = height or DEFAULT_HEIGHT
        self._camera = None
        self._cv2 = None
        self._stop_event = threading.Event()
        self._frame_lock = threading.Lock()
        self._capture_thread = None
        self._latest_frame = None
        self._read_error = None
        self.resolution = None
        self.actual_fps = float(TARGET_FPS)

    def open(self):
        system_packages = "/usr/lib/python3/dist-packages"
        if system_packages not in sys.path:
            sys.path.append(system_packages)
        try:
            from picamera2 import Picamera2
            import cv2
        except (ImportError, OSError, RuntimeError) as exc:
            raise CameraError("Picamera2 is not installed on this Raspberry Pi.") from exc

        camera = None
        try:
            camera = Picamera2(camera_num=self.device)
            configuration = camera.create_video_configuration(
                main={"size": (self.width, self.height), "format": "BGR888"},
                controls={"FrameRate": TARGET_FPS},
                buffer_count=2,
            )
            camera.configure(configuration)
            camera.start()
        except (OSError, RuntimeError, ValueError, IndexError):
            if camera is not None:
                camera.close()
                camera = None
            try:
                camera = Picamera2(camera_num=self.device)
                configuration = camera.create_video_configuration(
                    main={"size": (self.width, self.height), "format": "BGR888"},
                    controls={"FrameRate": 30},
                    buffer_count=2,
                )
                camera.configure(configuration)
                camera.start()
                self.actual_fps = 30.0
            except (OSError, RuntimeError, ValueError, IndexError) as exc:
                if camera is not None:
                    camera.close()
                raise CameraError(
                    f"could not start Raspberry Pi camera {self.device}: {exc}"
                ) from exc

        self._camera = camera
        self._cv2 = cv2
        self._stop_event.clear()
        self._capture_thread = threading.Thread(
            target=self._capture_frames,
            name=f"HarvestHand-picamera-{self.device}",
            daemon=True,
        )
        self._capture_thread.start()
        return self

    def _capture_frames(self):
        camera = self._camera
        while not self._stop_event.is_set():
            try:
                frame = camera.capture_array("main")
            except (OSError, RuntimeError) as exc:
                with self._frame_lock:
                    self._latest_frame = None
                    self._read_error = str(exc)
                return
            with self._frame_lock:
                self._latest_frame = frame

    def read(self):
        if self._camera is None:
            return None
        with self._frame_lock:
            frame = self._latest_frame
            error = self._read_error
        if error:
            raise CameraError(
                f"Raspberry Pi camera {self.device} failed while reading a frame: {error}"
            )
        if frame is None:
            return None
        try:
            surface = _frame_to_surface(self._cv2, frame)
        except self._cv2.error as exc:
            raise CameraError(
                f"Raspberry Pi camera {self.device} failed while converting a frame: {exc}"
            ) from exc
        self.resolution = surface.get_size()
        return surface

    def read_preview(self):
        if self._camera is None:
            return None
        with self._frame_lock:
            frame = self._latest_frame
            error = self._read_error
        if error:
            raise CameraError(
                f"Raspberry Pi camera {self.device} failed while reading a preview "
                f"frame: {error}"
            )
        if frame is None:
            return None
        try:
            return _preview_frame_to_surface(self._cv2, frame)
        except self._cv2.error as exc:
            raise CameraError(
                f"Raspberry Pi camera {self.device} failed while converting a "
                f"preview frame: {exc}"
            ) from exc

    def release(self):
        self._stop_event.set()
        camera = self._camera
        self._camera = None
        try:
            if camera is not None:
                try:
                    camera.stop()
                finally:
                    camera.close()
        finally:
            if self._capture_thread is not None:
                self._capture_thread.join(timeout=1.0)
                self._capture_thread = None
            with self._frame_lock:
                self._latest_frame = None
                self._read_error = None
            self.resolution = None

    @property
    def is_open(self):
        return self._camera is not None


def _frame_to_surface(cv2, frame):
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    height, width = rgb.shape[:2]
    return pygame.image.frombuffer(
        rgb.tobytes(), (width, height), "RGB"
    ).copy()


def _preview_frame_to_surface(cv2, frame):
    height, width = frame.shape[:2]
    scale = min(
        1.0,
        PREVIEW_MAX_WIDTH / width,
        PREVIEW_MAX_HEIGHT / height,
    )
    if scale < 1.0:
        size = (max(1, round(width * scale)), max(1, round(height * scale)))
        frame = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
    return _frame_to_surface(cv2, frame)



# ── Folder replay ───────────────────────────────────────────

class FolderCamera(_Base):
    """Cycles through images in a folder, then holds on the last.

    This is the development path: record a few dozen photos of each
    card with the actual Pi camera, drop them in a folder, and the
    whole recognition pipeline can then be developed and tested on
    a laptop with no camera and no OpenCV at all.
    """

    backend = "folder"
    EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".webp")

    def __init__(self, path, loop=True):
        self.path = path
        self.loop = loop
        self._files = []
        self._i = 0
        self._last = None

    def open(self):
        if not os.path.isdir(self.path):
            raise CameraError(f"no such folder: {self.path}")
        self._files = [
            os.path.join(self.path, n)
            for n in sorted(os.listdir(self.path))
            if n.lower().endswith(self.EXTS)
        ]
        if not self._files:
            raise CameraError(f"no images in {self.path}")
        self._i = 0
        return self

    def read(self):
        if not self._files:
            return None
        if self._i >= len(self._files):
            if not self.loop:
                return self._last          # hold the final frame
            self._i = 0
        try:
            img = pygame.image.load(self._files[self._i])
        except (pygame.error, OSError):
            self._i += 1
            return self.read()
        self._last = img
        self._i += 1
        return img

    def release(self):
        self._files = []
        self._last = None

    @property
    def is_open(self):
        return bool(self._files)

    def __len__(self):
        return len(self._files)


# ── Null ────────────────────────────────────────────────────

class NullCamera(_Base):
    """A camera that is not there. Used by tests and on dev PCs."""

    backend = "null"

    def open(self):
        return self

    def read(self):
        return None

    @property
    def is_open(self):
        return True


# ── Factory ─────────────────────────────────────────────────

def open_camera(kind="auto", device=0, path=None, loop=True,
                width=None, height=None, focus=None):
    """Build and open a camera source.

    kind: "opencv" | "folder" | "null" | "auto"
    width/height: optional requested OpenCV frame size; by default the
                  camera backend selects a supported mode.
    focus:        optional manual focus value; disables autofocus (see
                  OpenCVCamera).

    Auto prefers a Raspberry Pi CSI camera when Picamera2 is
    available, then scans OpenCV devices before falling back to
    a null source, so a missing camera never crashes the game.
    """
    if kind == "null":
        return NullCamera().open()
    if kind == "folder":
        if not path:
            raise CameraError("folder source needs a path")
        return FolderCamera(path, loop).open()
    if kind == "opencv":
        return OpenCVCamera(device, width, height, focus).open()
    if kind != "auto":
        raise CameraError(f"unknown camera kind: {kind}")

    if sys.platform.startswith("linux"):
        try:
            return RaspberryPiCamera(device, width, height).open()
        except CameraError:
            pass

    candidates = [device] + [index for index in range(10) if index != device]
    for candidate in candidates:
        try:
            return OpenCVCamera(candidate, width, height, focus).open()
        except CameraError:
            continue

    print("[cardscan] no live camera found; continuing without one")
    return NullCamera().open()
