import unittest
from unittest.mock import patch

import pygame

from popups import settings


class SettingsTouchTests(unittest.TestCase):
    def setUp(self):
        panel = pygame.Rect(56, 38, 688, 403)
        close_rect = pygame.Rect(706, 48, 28, 16)
        with (
            patch.object(settings.base, "make_panel_rect", return_value=panel),
            patch.object(settings.base, "make_close_rect", return_value=close_rect),
        ):
            settings.init(800, 480, lambda: None)

    def tearDown(self):
        settings.close()

    def test_settings_controls_have_touch_sized_hit_targets(self):
        controls = [
            settings._close_hit_rect,
            settings._display_hit_rect,
            settings._camera_minus_hit_rect,
            settings._camera_plus_hit_rect,
            settings._camera_retry_hit_rect,
        ] + [
            settings.base.make_touch_rect(rect)
            for rect in settings._slider_rects.values()
        ]

        self.assertTrue(all(rect.width >= 48 and rect.height >= 48 for rect in controls))

    def test_camera_plus_target_responds_outside_its_visual_edge(self):
        point = (
            settings._camera_plus_rect.centerx,
            settings._camera_plus_rect.top - 2,
        )
        self.assertFalse(settings._camera_plus_rect.collidepoint(point))

        with patch.object(settings, "_select_camera") as select_camera:
            settings.handle_tap(*point)

        select_camera.assert_called_once_with(1)


if __name__ == "__main__":
    unittest.main()
