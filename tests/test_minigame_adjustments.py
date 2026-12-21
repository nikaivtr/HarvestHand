import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pygame

from minigames import whack_a_pest
from minigames.ingredient_puzzle import scene as ingredient_puzzle
from minigames.ingredient_puzzle.results_screen import ResultsScreen
from scenes import memory_game


class MinigameAdjustmentTests(unittest.TestCase):
    def test_memory_game_has_three_easy_levels(self):
        self.assertEqual(memory_game._LEVEL_PAIRS, (2, 3, 4))

    def test_bug_spawn_and_movement_are_slower_in_late_levels(self):
        previous = (
            whack_a_pest._level,
            whack_a_pest._level_started,
            whack_a_pest._plants,
            whack_a_pest._pests,
            whack_a_pest._next_pest_id,
        )
        try:
            whack_a_pest._plants = {(0, 0)}
            for level, minimum_move, minimum_spawn in (
                (4, 2.3, 1.4),
                (5, 0.95, 0.95),
            ):
                with self.subTest(level=level):
                    now = 100.0
                    whack_a_pest._level = level
                    whack_a_pest._level_started = now
                    whack_a_pest._pests = []
                    whack_a_pest._next_pest_id = 0
                    self.assertGreaterEqual(
                        whack_a_pest._spawn_interval(now), minimum_spawn
                    )
                    with patch(
                        "minigames.whack_a_pest.random.choice",
                        side_effect=lambda choices: choices[0],
                    ):
                        self.assertTrue(whack_a_pest._spawn_pest(now))
                    self.assertGreaterEqual(
                        whack_a_pest._pests[0]["interval"], minimum_move
                    )
        finally:
            (
                whack_a_pest._level,
                whack_a_pest._level_started,
                whack_a_pest._plants,
                whack_a_pest._pests,
                whack_a_pest._next_pest_id,
            ) = previous

    def test_ingredient_puzzle_buttons_fit_touchscreen_without_overlap(self):
        previous_size = ingredient_puzzle.WIDTH, ingredient_puzzle.HEIGHT
        previous_manager = ingredient_puzzle._level_mgr
        try:
            ingredient_puzzle.WIDTH, ingredient_puzzle.HEIGHT = 800, 480
            ingredient_puzzle._level_mgr = SimpleNamespace(
                get_config=lambda: {"rotation": True}
            )
            rects = list(ingredient_puzzle._button_rects().values())
            for rect in rects:
                self.assertGreaterEqual(rect.left, 0)
                self.assertGreaterEqual(rect.top, 0)
                self.assertLessEqual(rect.right, 800)
                self.assertLessEqual(rect.bottom, 480)
                self.assertGreaterEqual(rect.height, 42)
            for index, rect in enumerate(rects):
                self.assertFalse(
                    any(rect.colliderect(other) for other in rects[index + 1:])
                )
        finally:
            ingredient_puzzle.WIDTH, ingredient_puzzle.HEIGHT = previous_size
            ingredient_puzzle._level_mgr = previous_manager

    def test_ingredient_results_buttons_fit_seven_inch_display(self):
        pygame.font.init()
        results = ResultsScreen(800, 480)
        for mode in ("complete", "victory", "timeup"):
            results.show(mode, 1, 100)
            rects = list(results.buttons.values())
            for rect in rects:
                self.assertGreaterEqual(rect.left, 0)
                self.assertGreaterEqual(rect.top, 0)
                self.assertLessEqual(rect.right, 800)
                self.assertLessEqual(rect.bottom, 480)
            self.assertFalse(rects[0].colliderect(rects[1]))


if __name__ == "__main__":
    unittest.main()
