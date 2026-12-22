"""Live camera card scan popup used by story action challenges."""

from functools import lru_cache

import pygame

import player_data
from cardscan import CameraError, CardScanner, CardScannerWorker
from popups import base


_W = _H = 0
_panel = None
_overlay = None
_preview_rect = None
_question_rect = None
_close_rect = None
_close_hit_rect = None
_retry_rect = None
_scanner = None
_runner = None
_start_requested = False
_preview_camera = None
_preview_frame = None
_preview_source_sequence = -1
_preview_image_rect = None
_guide_rect = None
_last_preview_ticks = 0
_card_name = ""
_question = ""
_on_complete = None
_on_cancel = None
_error = ""
_status = ""
_retry_enabled = False
_pending_match_at = 0
_expected_card = None

_CREAM = (255, 246, 220)
_GREEN = (79, 119, 62)
_BORDER = (226, 205, 157)


def init(width: int, height: int):
    global _W, _H, _panel, _overlay, _preview_rect, _question_rect, _close_rect
    global _close_hit_rect, _retry_rect, _scanner, _runner
    global _pending_match_at, _preview_frame, _last_preview_ticks
    global _preview_camera, _preview_source_sequence, _preview_image_rect
    global _guide_rect, _start_requested
    if _runner is not None:
        _runner.stop()
    elif _scanner is not None:
        _scanner.cancel()
    _preview_camera = None
    _start_requested = False
    _W, _H = width, height
    if _overlay is None or _overlay.get_size() != (_W, _H):
        _overlay = pygame.Surface((_W, _H), pygame.SRCALPHA)
        _overlay.fill((0, 0, 0, 190))
    panel_width = int(_W * 0.88)
    panel_height = int(_H * 0.88)
    _panel = pygame.Rect(0, 0, panel_width, panel_height)
    _panel.center = (_W // 2, _H // 2)

    preview_width = int(_panel.width * 0.60)
    preview_height = int(_panel.height * 0.60)
    _preview_rect = pygame.Rect(0, 0, preview_width, preview_height)
    _preview_rect.center = (
        _panel.centerx,
        _panel.top + int(_panel.height * 0.54),
    )
    _question_rect = pygame.Rect(
        _panel.left + int(_panel.width * 0.08),
        _panel.top + int(_panel.height * 0.13),
        int(_panel.width * 0.84),
        int(_panel.height * 0.10),
    )
    close_size = max(34, int(min(_W, _H) * 0.065))
    _close_rect = pygame.Rect(
        _panel.right - close_size - 12,
        _panel.top + 12,
        close_size,
        close_size,
    )
    _close_hit_rect = pygame.Rect(0, 0, max(48, close_size), max(48, close_size))
    _close_hit_rect.center = _close_rect.center
    _retry_rect = pygame.Rect(
        0,
        0,
        min(int(_panel.width * 0.38), max(150, int(_W * 0.24))),
        max(48, int(_H * 0.065)),
    )
    _retry_rect.center = (
        _panel.centerx,
        _panel.bottom - int(_panel.height * 0.10),
    )
    _scanner = CardScanner(confirm_frames=4)
    _pending_match_at = 0
    _preview_frame = None
    _preview_source_sequence = -1
    _preview_image_rect = None
    _guide_rect = None
    _last_preview_ticks = 0


def open(card_name: str, question: str, on_complete=None, on_cancel=None,
         expected_card=None):
    global _card_name, _question, _on_complete, _on_cancel, _expected_card
    global _error, _status, _retry_enabled, _pending_match_at
    global _preview_frame, _preview_source_sequence, _preview_image_rect
    global _guide_rect, _last_preview_ticks
    close()
    _card_name = card_name
    _question = question
    _on_complete = on_complete
    _on_cancel = on_cancel
    _expected_card = expected_card
    _error = ""
    _retry_enabled = False
    _status = "Opening camera..."
    _pending_match_at = 0
    _preview_frame = None
    _preview_source_sequence = -1
    _preview_image_rect = None
    _guide_rect = None
    _last_preview_ticks = 0
    _start_scan(expected_card=expected_card)


def _start_scan(expected_card=None):
    global _error, _status, _retry_enabled, _runner, _start_requested
    global _preview_camera
    if expected_card is None:
        expected_card = _expected_card
    if _scanner is None:
        return
    if _runner is not None:
        if _runner.is_alive():
            _runner.stop()
            _start_requested = True
            _status = "Finishing the previous scan..."
            return
        _runner.join(0)
        _runner = None
    _start_requested = False
    _retry_enabled = False
    _preview_camera = None
    card = _scanner.start(_card_name, expected_card=expected_card)
    if card is None:
        _error = f"Unrecognized card in story: {_card_name}"
        _status = "This card is not in the scanner catalog."
        return
    if not _scanner.trained and not _scanner.targeted:
        _error = "No current trained card model. Run tools/train_cards.py."
        _status = "Train the card samples before scanning."
        return
    if not _scanner.can_recognize and not _scanner.targeted:
        _error = "The model has only one trained card class."
        _status = "Train samples for at least one more card to enable scanning."
        return
    settings = player_data.get_settings()
    try:
        camera_source = _scanner.open_camera(
            kind="auto",
            device=settings["camera_device"],
        )
        if camera_source.backend == "null":
            raise CameraError("No compatible camera was found.")
    except CameraError as exc:
        _scanner.cancel()
        _error = str(exc)
        _status = "Camera unavailable. Check focus and connection, then retry."
        _retry_enabled = True
        return
    _preview_camera = camera_source
    _runner = CardScannerWorker(_scanner).start()
    _error = ""
    _status = f"Show the {card.name} to the camera."


def close():
    global _pending_match_at, _preview_frame, _last_preview_ticks
    global _preview_camera, _preview_source_sequence, _preview_image_rect
    global _guide_rect, _start_requested
    _pending_match_at = 0
    _start_requested = False
    _preview_frame = None
    _preview_source_sequence = -1
    _preview_image_rect = None
    _guide_rect = None
    _last_preview_ticks = 0
    _preview_camera = None
    if _runner is not None:
        _runner.stop()
    elif _scanner is not None:
        _scanner.cancel()


def _cancel():
    global _on_cancel
    close()
    callback = _on_cancel
    _on_cancel = None
    if callback is not None:
        callback()


def handle_tap(px: int, py: int) -> bool:
    if _close_hit_rect and _close_hit_rect.collidepoint(px, py):
        _cancel()
    elif (
        _retry_enabled
        and _retry_rect
        and _retry_rect.collidepoint(px, py)
        and _error
    ):
        _start_scan()
    return True


@lru_cache(maxsize=64)
def _font(size, bold=False):
    return pygame.font.SysFont(None, max(16, size), bold=bold)


@lru_cache(maxsize=128)
def _fit(text, size, max_width, color, bold=False):
    rendered = _font(size, bold).render(text, True, color)
    if rendered.get_width() <= max_width:
        return rendered
    new_height = max(1, round(rendered.get_height() * max_width / rendered.get_width()))
    return pygame.transform.smoothscale(rendered, (max_width, new_height))


@lru_cache(maxsize=64)
def _wrapped_lines(text, size, width):
    font = _font(size)
    words = text.split()
    lines = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and font.size(candidate)[0] > width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return tuple(lines)


def _draw_wrapped(surface, text, rect, size, color):
    font = _font(size)
    y = rect.top
    for line in _wrapped_lines(text, size, rect.width):
        rendered = _fit(line, size, rect.width, color)
        surface.blit(rendered, rendered.get_rect(midtop=(rect.centerx, y)))
        y += font.get_linesize()


def _draw_button(surface, rect, label):
    pygame.draw.rect(surface, _GREEN, rect, border_radius=10)
    pygame.draw.rect(surface, _BORDER, rect, width=2, border_radius=10)
    text = _fit(label, int(_H * 0.032), rect.width - 16, _CREAM, bold=True)
    surface.blit(text, text.get_rect(center=rect.center))


def _update_scanner():
    global _runner, _start_requested, _status, _error, _retry_enabled
    global _pending_match_at
    if _start_requested:
        if _runner is not None and _runner.is_alive():
            return
        if _runner is not None:
            _runner.join(0)
            _runner = None
        _start_requested = False
        _start_scan()
        return
    if _runner is None or _error:
        return
    now = pygame.time.get_ticks()
    if _pending_match_at:
        if now >= _pending_match_at:
            callback = _on_complete
            close()
            if callback is not None:
                callback()
        return
    snapshot = _runner.snapshot()
    if snapshot["error"]:
        _error = snapshot["error"]
        _status = "Recognition failed. Check the message and retry."
        _retry_enabled = True
        return
    if snapshot["saw_frame"]:
        _status = snapshot["status"]
    for result, read in snapshot["results"]:
        if result.status == result.MATCH:
            _status = f"Matched {result.card.replace('_', ' ').title()} ({result.score:.0%})."
            _pending_match_at = now + 1500
        elif result.status == result.WRONG:
            marker_id = read.get("marker_id")
            source = f"ArUco ID {marker_id}" if marker_id is not None else "image model"
            _status = (
                f"Detected {result.card.replace('_', ' ').title()}; "
                f"{source} read; show the requested card."
            )
        elif result.status == result.REJECTED:
            _status = "Card not verified. Show the requested card and hold it steady."


def draw(surface: pygame.Surface):
    global _preview_frame, _preview_source_sequence, _preview_image_rect
    global _guide_rect, _last_preview_ticks, _error, _status, _retry_enabled
    if _panel is None:
        return
    _update_scanner()

    surface.blit(_overlay, (0, 0))
    pygame.draw.rect(surface, (30, 30, 45), _panel, border_radius=14)
    pygame.draw.rect(surface, _BORDER, _panel, width=3, border_radius=14)

    title = _fit(
        f"Scan: {_card_name}",
        int(_H * 0.052),
        int(_panel.width * 0.78),
        _CREAM,
        bold=True,
    )
    surface.blit(title, title.get_rect(midtop=(
        _panel.centerx, _panel.top + int(_panel.height * 0.035)
    )))
    _draw_wrapped(surface, _question, _question_rect, int(_H * 0.032), (225, 225, 215))

    pygame.draw.rect(surface, (8, 12, 12), _preview_rect, border_radius=10)
    pygame.draw.rect(surface, (116, 131, 105), _preview_rect, width=2, border_radius=10)
    now = pygame.time.get_ticks()
    if _preview_camera is not None and now - _last_preview_ticks >= 33:
        _last_preview_ticks = now
        try:
            frame = _preview_camera.read_preview()
            sequence = _preview_camera.preview_sequence
            if frame is None:
                _preview_frame = None
                _preview_source_sequence = -1
                _preview_image_rect = None
                _guide_rect = None
            elif sequence != _preview_source_sequence:
                _preview_frame = base.fit_surface(
                    frame,
                    (_preview_rect.width - 8, _preview_rect.height - 8),
                )
                _preview_source_sequence = sequence
                _preview_image_rect = _preview_frame.get_rect(
                    center=_preview_rect.center
                )
                guide_side = int(min(_preview_frame.get_size()) * 0.86)
                _guide_rect = pygame.Rect(0, 0, guide_side, guide_side)
                _guide_rect.center = _preview_image_rect.center
        except CameraError as exc:
            _error = str(exc)
            _status = "Camera read failed. Check focus and connection, then retry."
            _retry_enabled = True
            close()
            _preview_frame = None
    frame = _preview_frame
    if frame is not None:
        surface.blit(frame, _preview_image_rect)
        pygame.draw.rect(surface, (125, 225, 130), _guide_rect, width=2, border_radius=6)
    else:
        message = _error or "Starting camera preview..."
        rendered = _fit(message, int(_H * 0.027), _preview_rect.width - 24, (245, 190, 145))
        surface.blit(rendered, rendered.get_rect(center=_preview_rect.center))

    status = _fit(_status, int(_H * 0.028), int(_panel.width * 0.82), _CREAM)
    status_y = _preview_rect.bottom + int(_panel.height * 0.03)
    surface.blit(status, status.get_rect(midtop=(_panel.centerx, status_y)))
    if _retry_enabled:
        _draw_button(surface, _retry_rect, "Retry camera")

    pygame.draw.rect(surface, (150, 55, 48), _close_rect, border_radius=8)
    pygame.draw.rect(surface, _BORDER, _close_rect, width=2, border_radius=8)
    close_label = _fit(
        "X", int(_H * 0.04), _close_rect.width, _CREAM, bold=True
    )
    surface.blit(close_label, close_label.get_rect(center=_close_rect.center))
