"""Verify text-only routing and the single selected workflow."""

import unittest
from unittest.mock import patch

from mealweek.hybrid import route, run_hybrid


class HybridTests(unittest.TestCase):
    def test_ordered_recipes_or_portions_use_agent(self):
        for text in (
            "СНАЧАЛА D0, если нельзя, то d1_garlic.",
            "На завтрак b0_fruit → b1.",
            "На обед 2,25 порции, запасной вариант — 1.75 порции.",
        ):
            with self.subTest(text=text):
                self.assertEqual(route(text), "agent_v4")

    def test_baseline_requires_no_feedback(self):
        for text in (
            "Сделай ужин поострее.",
            "Если можно, поставь 2 порции d1.",
            "Сначала проверь d0, затем оставь D0.",
            "Убери b1 и b2 из меню.",
            "По 2 порции на обед и 1,5 порции на ужин.",
        ):
            with self.subTest(text=text):
                self.assertEqual(route(text), "baseline_v3")

    def test_only_selected_workflow_runs_even_on_failure(self):
        for text, expected in (
            ("Меню без бананов.", "baseline_v3"),
            ("Сначала d1, затем d2.", "agent_v4"),
        ):
            with self.subTest(text=text), patch("mealweek.hybrid.run_workflow") as run:
                public = {"text": text, "state": {}}
                catalog, client = {}, object()
                run.return_value = {"error": "invalid_command"}
                method, result = run_hybrid(public, catalog, client)
                self.assertEqual(method, expected)
                self.assertIs(result, run.return_value)
                run.assert_called_once_with(public, catalog, client, method=expected, max_calls=6)


if __name__ == "__main__":
    unittest.main()
