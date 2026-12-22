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
import time

import pygame


DEFAULT_WIDTH = 1280
DEFAULT_HEIGHT = 720
TARGET_FPS = 60
PREVIEW_MAX_WIDTH = 640
PREVIEW_MAX_HEIGHT = 360
DIAGNOSTICS_ENV = "HARVESTHAND_CAMERA_DIAGNOSTICS"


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


def diagnostics_enabled():
    return os.environ.get(DIAGNOSTICS_ENV, "").strip().lower() in {
        "1", "true", "yes", "on"
    }


class _LiveCamera(_Base):
    """Shared latest-frame state and metrics for physical camera backends."""

    def _init_live_state(self, camera_label):
        self._camera_label = camera_label
        self._frame_lock = threading.Lock()
        self._frame_condition = threading.Condition(self._frame_lock)
        self._capture_lock = threading.Lock()
        self._latest_frame = None
        self._frame_sequence = 0
        self._frame_timestamp = 0.0
        self._last_read_sequence = 0
        self._last_read_timestamp = 0.0
        self._read_error = None
        self._preview_surface = None
        self._preview_buffer = None
        self._preview_surface_sequence = -1
        self._diagnostics_enabled = diagnostics_enabled()
        self._capture_window_start = None
        self._capture_window_frames = 0
        self._measured_capture_fps = 0.0
        self._preview_window_start = None
        self._preview_window_requests = 0
        self._preview_refresh_fps = 0.0
        self._preview_conversion_count = 0
        self._preview_conversion_seconds = 0.0
        self._preview_cache_hits = 0

    def _publish_frame(self, frame):
        captured_at = time.monotonic()
        with self._frame_condition:
            self._latest_frame = frame
            self._frame_sequence += 1
            self._frame_timestamp = captured_at
            self._read_error = None
            if self._diagnostics_enabled:
                self._record_capture_rate(captured_at)
            self._frame_condition.notify_all()
            return self._frame_sequence, captured_at

    def _publish_empty_frame(self):
        with self._frame_condition:
            self._latest_frame = None
            self._frame_condition.notify_all()

    def _publish_error(self, error):
        with self._frame_condition:
            self._latest_frame = None
            self._read_error = str(error)
            self._frame_condition.notify_all()

    def _clear_frame_state(self):
        with self._frame_condition:
            self._latest_frame = None
            self._read_error = None
            self._preview_surface = None
            self._preview_buffer = None
            self._preview_surface_sequence = -1
            self._frame_condition.notify_all()

    def _record_capture_rate(self, captured_at):
        if self._capture_window_start is None:
            self._capture_window_start = captured_at
            self._capture_window_frames = 1
            return
        self._capture_window_frames += 1
        elapsed = captured_at - self._capture_window_start
        if elapsed >= 1.0:
            self._measured_capture_fps = (
                (self._capture_window_frames - 1) / elapsed
            )
            self._capture_window_start = captured_at
            self._capture_window_frames = 1

    def _record_preview_request(self, requested_at):
        if self._preview_window_start is None:
            self._preview_window_start = requested_at
            self._preview_window_requests = 1
            return
        self._preview_window_requests += 1
        elapsed = requested_at - self._preview_window_start
        if elapsed >= 1.0:
            self._preview_refresh_fps = (
                (self._preview_window_requests - 1) / elapsed
            )
            self._preview_window_start = requested_at
            self._preview_window_requests = 1

    def _raise_read_error(self, error):
        if error:
            raise CameraError(
                f"{self._camera_label} failed while reading a frame: {error}"
            )

    @property
    def latest_frame_sequence(self):
        with self._frame_lock:
            return self._frame_sequence

    @property
    def latest_frame_timestamp(self):
        with self._frame_lock:
            return self._frame_timestamp

    @property
    def last_read_sequence(self):
        with self._frame_lock:
            return self._last_read_sequence

    @property
    def last_read_timestamp(self):
        with self._frame_lock:
            return self._last_read_timestamp

    @property
    def preview_sequence(self):
        with self._frame_lock:
            return self._preview_surface_sequence

    def wait_for_new_frame(self, after_sequence, stop_event, timeout=0.1):
        with self._frame_condition:
            if self._read_error:
                self._raise_read_error(self._read_error)
            if (
                self._frame_sequence <= after_sequence
                and not stop_event.is_set()
            ):
                self._frame_condition.wait_for(
                    lambda: (
                        self._frame_sequence > after_sequence
                        or self._read_error is not None
                        or stop_event.is_set()
                    ),
                    timeout=max(0.0, timeout),
                )
            if self._read_error:
                self._raise_read_error(self._read_error)
            return (
                self._frame_sequence > after_sequence
                and not stop_event.is_set()
            )

    def read_versioned(self):
        with self._frame_lock:
            frame = self._latest_frame
            sequence = self._frame_sequence
            timestamp = self._frame_timestamp
            error = self._read_error
        self._raise_read_error(error)
        if frame is None:
            return None, sequence, timestamp
        try:
            surface = _frame_to_surface(self._cv2, frame)
        except (self._cv2.error, pygame.error, TypeError, ValueError) as exc:
            raise CameraError(
                f"{self._camera_label} failed while converting a frame: {exc}"
            ) from exc
        with self._frame_lock:
            self._last_read_sequence = sequence
            self._last_read_timestamp = timestamp
        self.resolution = surface.get_size()
        return surface, sequence, timestamp

    def read(self):
        return self.read_versioned()[0]

    def read_preview(self):
        requested_at = time.monotonic()
        with self._frame_lock:
            if self._diagnostics_enabled:
                self._record_preview_request(requested_at)
            frame = self._latest_frame
            sequence = self._frame_sequence
            error = self._read_error
            if (
                frame is not None
                and self._preview_surface_sequence == sequence
            ):
                if self._diagnostics_enabled:
                    self._preview_cache_hits += 1
                return self._preview_surface
        self._raise_read_error(error)
        if frame is None:
            return None

        started = time.monotonic()
        try:
            surface, pixel_buffer = _preview_frame_to_surface(
                self._cv2, frame
            )
        except (self._cv2.error, pygame.error, TypeError, ValueError) as exc:
            raise CameraError(
                f"{self._camera_label} failed while converting a preview "
                f"frame: {exc}"
            ) from exc
        elapsed = time.monotonic() - started

        with self._frame_lock:
            if self._diagnostics_enabled:
                self._preview_conversion_count += 1
                self._preview_conversion_seconds += elapsed
            if sequence > self._preview_surface_sequence:
                self._preview_surface = surface
                self._preview_buffer = pixel_buffer
                self._preview_surface_sequence = sequence
            if self._preview_surface_sequence > sequence:
                return self._preview_surface
            return surface

    def diagnostics_snapshot(self):
        with self._frame_lock:
            average_conversion = (
                1000.0 * self._preview_conversion_seconds
                / self._preview_conversion_count
                if self._preview_conversion_count
                else 0.0
            )
            return {
                "capture_fps": self._measured_capture_fps,
                "preview_fps": self._preview_refresh_fps,
                "preview_conversion_ms_avg": average_conversion,
                "preview_conversions": self._preview_conversion_count,
                "preview_cache_hits": self._preview_cache_hits,
            }


# ── OpenCV ──────────────────────────────────────────────────

class OpenCVCamera(_LiveCamera):
    """A live camera through OpenCV.

    Capture publishes sequence-tagged BGR frames. Recognition reads a
    full-resolution snapshot, while preview conversion is cached per
    sequence and limited to the display dimensions.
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
        self._init_live_state(f"camera {device}")
        self._stop_event = threading.Event()
        self._capture_thread = None
        self.actual_fps = 0.0

    def open(self):
        if self._capture_thread is not None:
            raise CameraError("camera is already open; release it before reopening")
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
        while True:
            with self._capture_lock:
                if self._stop_event.is_set():
                    return
                try:
                    ok, frame = capture.read()
                except self._cv2.error as exc:
                    self._publish_error(exc)
                    return
            if not ok or frame is None:
                self._publish_empty_frame()
                self._stop_event.wait(0.01)
                continue
            self._publish_frame(frame)

    def release(self):
        self._stop_event.set()
        thread = self._capture_thread
        if thread is not None:
            thread.join(timeout=1.0)
        with self._capture_lock:
            capture = self._cap
            self._cap = None
            if capture is not None:
                capture.release()
        if thread is not None:
            thread.join()
            self._capture_thread = None
        self._clear_frame_state()
        self.resolution = None

    @property
    def is_open(self):
        with self._capture_lock:
            return self._cap is not None


class RaspberryPiCamera(_LiveCamera):
    """Capture a CSI camera through Raspberry Pi's supported Picamera2 stack."""

    backend = "picamera2"

    def __init__(self, device=0, width=None, height=None):
        self.device = device
        self.width = width or DEFAULT_WIDTH
        self.height = height or DEFAULT_HEIGHT
        self._init_live_state(f"Raspberry Pi camera {device}")
        self._camera = None
        self._cv2 = None
        self._stop_event = threading.Event()
        self._capture_thread = None
        self.resolution = None
        self.actual_fps = float(TARGET_FPS)

    def open(self):
        if self._capture_thread is not None:
            raise CameraError(
                "Raspberry Pi camera is already open; release it before reopening"
            )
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
        while True:
            with self._capture_lock:
                if self._stop_event.is_set():
                    return
                try:
                    frame = camera.capture_array("main")
                except (OSError, RuntimeError) as exc:
                    self._publish_error(exc)
                    return
            self._publish_frame(frame)

    def release(self):
        self._stop_event.set()
        thread = self._capture_thread
        if thread is not None:
            thread.join(timeout=1.0)
        with self._capture_lock:
            camera = self._camera
            self._camera = None
            if camera is not None:
                try:
                    camera.stop()
                finally:
                    camera.close()
        if thread is not None:
            thread.join()
            self._capture_thread = None
        try:
            self._clear_frame_state()
        finally:
            self.resolution = None

    @property
    def is_open(self):
        with self._capture_lock:
            return self._camera is not None


def _frame_to_surface(cv2, frame):
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    height, width = rgb.shape[:2]
    surface, _ = _surface_from_rgb(rgb, width, height, copy=True)
    return surface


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
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    height, width = rgb.shape[:2]
    return _surface_from_rgb(rgb, width, height, copy=False)


def _surface_from_rgb(rgb, width, height, copy):
    try:
        surface = pygame.image.frombuffer(rgb, (width, height), "RGB")
        backing = rgb
    except (TypeError, ValueError, pygame.error):
        backing = rgb.tobytes()
        surface = pygame.image.frombuffer(backing, (width, height), "RGB")
    if copy:
        return surface.copy(), None
    return surface, backing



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
