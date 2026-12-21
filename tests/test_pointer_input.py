import unittest

from popups import score_prompt
from pointer_input import PointerEventGate


class PointerEventGateTests(unittest.TestCase):
    def test_touch_and_synthesized_mouse_down_dispatch_only_once(self):
        gate = PointerEventGate()

        self.assertTrue(gate.accept("finger", "down", (120, 240), 100))
        self.assertFalse(
            gate.accept("mouse", "down", (122, 241), 120)
        )
        self.assertFalse(
            gate.accept(
                "mouse", "down", (120, 240), 130, generated_by_touch=True
            )
        )

    def test_real_followup_mouse_tap_is_not_suppressed(self):
        gate = PointerEventGate()

        self.assertTrue(gate.accept("finger", "down", (120, 240), 100))
        self.assertTrue(gate.accept("mouse", "down", (120, 240), 500))
        self.assertTrue(gate.accept("mouse", "down", (400, 240), 520))

    def test_matching_release_events_are_deduplicated(self):
        gate = PointerEventGate()

        self.assertTrue(gate.accept("finger", "up", (120, 240), 100))
        self.assertFalse(gate.accept("mouse", "up", (120, 240), 120))

    def test_mouse_pair_after_finger_release_is_still_one_tap(self):
        gate = PointerEventGate()

        self.assertTrue(gate.accept("finger", "down", (120, 240), 100))
        self.assertTrue(gate.accept("finger", "up", (120, 240), 110))
        self.assertFalse(gate.accept("mouse", "down", (120, 240), 120))
        self.assertFalse(gate.accept("mouse", "up", (120, 240), 130))

    def test_same_source_duplicate_down_is_filtered_but_later_tap_works(self):
        gate = PointerEventGate()

        self.assertTrue(gate.accept("mouse", "down", (120, 240), 100))
        self.assertTrue(gate.accept("mouse", "up", (120, 240), 110))
        self.assertFalse(gate.accept("mouse", "down", (122, 240), 130))
        self.assertTrue(gate.accept("mouse", "down", (122, 240), 300))

    def test_quick_taps_on_adjacent_keyboard_keys_are_kept(self):
        gate = PointerEventGate()

        self.assertTrue(gate.accept("finger", "down", (100, 240), 100))
        self.assertTrue(gate.accept("finger", "up", (100, 240), 110))
        self.assertTrue(gate.accept("finger", "down", (156, 240), 150))

    def test_score_keyboard_targets_fit_the_touchscreen_layout(self):
        score_prompt.init(800, 480)

        self.assertGreaterEqual(
            min(rect.height for _, rect in score_prompt._keyboard_buttons),
            36,
        )
        self.assertGreaterEqual(score_prompt._space_rect.height, 36)
        controls = [
            rect for _, rect in score_prompt._keyboard_buttons
        ] + [score_prompt._space_rect]
        self.assertTrue(all(score_prompt._panel.contains(rect) for rect in controls))
        for index, rect in enumerate(controls):
            self.assertFalse(
                any(rect.colliderect(other) for other in controls[index + 1:])
            )


if __name__ == "__main__":
    unittest.main()
