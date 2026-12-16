"""Safety, isolation and inference-contract tests; no API or dataset downloads."""

import copy
import json
import unittest

from mealweek.agent_v2 import decode, run_agent
from mealweek.engine import MEALS, Session, totals
from mealweek.llm import run_case
from mealweek.scoring import evaluate, mcnemar, wilson


def fixture():
    nutrients = {"kcal": 100, "protein": 5, "fat": 2, "carbs": 15}
    catalog = {
        "ingredients": {"rice": {"nutrients": nutrients}, "sugar": {"nutrients": nutrients}},
        "recipes": {},
    }
    for meal in MEALS:
        r = {
            "grams": {"rice": 100},
            "family": meal,
            "meal": meal,
            "name": meal,
            "taste": "neutral",
            "minutes": 10,
            "equipment": "stove",
        }
        catalog["recipes"][meal] = r
        catalog["recipes"][meal + "_sweet"] = {
            **r,
            "taste": "sweet",
            "grams": {"rice": 100, "sugar": 1},
        }
    plan = [
        {"day": day, "meal": m, "recipe_id": m, "servings": 2, "cooked": False}
        for day in range(1, 8)
        for m in MEALS
    ]
    days, shopping = totals(plan, catalog)
    state = {
        "version": 1,
        "plan": plan,
        "shopping": shopping,
        "history": [],
        "profile": {"target": days[0], "exclude": [], "max_minutes": 20, "equipment": ["stove"]},
    }
    return catalog, state


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.catalog, self.state = fixture()
        self.session = Session(self.state, self.catalog)
        self.command = {"action": "edit", "day": 2, "meal": "breakfast", "taste": "sweet"}

    def test_preview_does_not_save_and_updates_only_target(self):
        result = self.session.prepare(self.command)
        self.assertEqual(result["status"], "preview")
        self.assertEqual(self.session.state, self.state)
        changed = [s for s, old in zip(result["plan"], self.state["plan"], strict=True) if s != old]
        self.assertEqual(len(changed), 1)
        self.assertEqual((changed[0]["day"], changed[0]["meal"]), (2, "breakfast"))
        self.assertAlmostEqual(result["shopping"]["sugar"], 2)

    def test_profile_exclusion_cannot_be_overridden(self):
        self.session.state["profile"]["exclude"] = ["sugar"]
        self.assertEqual(self.session.prepare(self.command)["status"], "infeasible")

    def test_history_exclusion_covers_other_flavors_of_same_recipe(self):
        self.session.state["history"] = ["breakfast"]
        result = self.session.prepare({"action": "week", "avoid_history": True})
        self.assertEqual(result["status"], "infeasible")

    def test_day_limits_not_week_average(self):
        self.catalog["recipes"]["breakfast_sweet"]["grams"]["sugar"] = 100
        self.assertEqual(self.session.prepare(self.command)["status"], "infeasible")

    def test_cooked_slot_is_locked(self):
        self.session.state["plan"][3]["cooked"] = True
        self.assertEqual(self.session.prepare(self.command)["reason"], "locked")

    def test_week_cannot_replace_cooked_slots(self):
        self.session.state["plan"][0]["cooked"] = True
        self.assertEqual(self.session.prepare({"action": "week"})["reason"], "locked")

    def test_zero_amount_is_not_an_excluded_ingredient(self):
        self.catalog["recipes"]["breakfast"]["grams"]["sugar"] = 0
        result = self.session.search(exclude=["sugar"], meal="breakfast")
        self.assertEqual([x["recipe_id"] for x in result], ["breakfast"])

    def test_unknown_ingredient_rejected(self):
        self.assertEqual(
            self.session.prepare({**self.command, "exclude": ["invented"]})["status"], "invalid"
        )

    def test_invalid_numbers_rejected(self):
        for value in (float("nan"), float("inf"), -1, True, 10):
            with self.subTest(value=value):
                self.assertEqual(
                    self.session.prepare({**self.command, "servings": value})["status"], "invalid"
                )

    def test_missing_target_does_not_pick_arbitrary_slot(self):
        self.assertEqual(self.session.prepare({"action": "edit"})["status"], "invalid")

    def test_confirmation_idempotency_and_atomic_snapshot(self):
        result = self.session.prepare(self.command)
        args = (result["preview_id"], 1, "operation")
        self.assertEqual(self.session.confirm(*args)["status"], "confirmation_required")
        self.assertEqual(self.session.state, self.state)
        saved = self.session.confirm(*args, user_confirmed=True)
        self.assertEqual(saved, self.session.confirm(*args, user_confirmed=True))
        self.assertEqual(self.session.state["version"], 2)
        self.assertEqual(self.session.state["shopping"], result["shopping"])
        different = self.session.confirm("other", 2, "operation", user_confirmed=True)
        self.assertEqual(different["status"], "operation_conflict")

    def test_conflict_cannot_write(self):
        result = self.session.prepare(self.command)
        self.session.state["version"] = 2
        self.assertEqual(
            self.session.confirm(result["preview_id"], 1, "x", user_confirmed=True)["status"],
            "conflict",
        )

    def test_invalid_new_preview_does_not_leave_old_preview(self):
        old = self.session.prepare(self.command)
        self.session.prepare({"action": "garbage"})
        self.assertEqual(
            self.session.confirm(old["preview_id"], 1, "x", user_confirmed=True)["status"],
            "unknown_preview",
        )

    def test_week_has_seven_complete_days(self):
        result = self.session.prepare({"action": "week"})
        self.assertEqual(result["status"], "preview")
        self.assertEqual(len(result["plan"]), 21)
        for day in result["days"]:
            for name, value in day.items():
                target = self.state["profile"]["target"][name]
                self.assertLessEqual(
                    abs(value - target), target * (0.05 if name == "kcal" else 0.1)
                )


class FakeClient:
    def __init__(self, messages):
        self.messages = iter(messages)
        self.n = 0

    def complete(self, messages, tools=None):
        self.n += 1
        return {
            "response": {
                "choices": [{"message": next(self.messages), "finish_reason": "stop"}],
                "usage": {"cost": 0},
            },
            "seconds": 0,
        }


class InferenceTests(unittest.TestCase):
    def setUp(self):
        self.catalog, state = fixture()
        self.public = {"text": "Составь неделю", "state": state}

    def test_baseline_exactly_one_call(self):
        client = FakeClient([{"role": "assistant", "content": '{"action":"week"}'}])
        result = run_case(self.public, self.catalog, "baseline", client)
        self.assertEqual(client.n, 1)
        self.assertTrue(result["finished"])
        self.assertEqual(result["outcome"]["status"], "preview")

    def test_agent_runs_tool_before_final_response(self):
        call = {
            "id": "call1",
            "type": "function",
            "function": {"name": "prepare", "arguments": json.dumps({"action": "week"})},
        }
        client = FakeClient(
            [
                {"role": "assistant", "content": None, "tool_calls": [call]},
                {"role": "assistant", "content": "Черновик готов"},
            ]
        )
        result = run_case(self.public, self.catalog, "agent", client)
        self.assertEqual(client.n, 2)
        self.assertTrue(result["finished"])
        self.assertTrue(result["state_unchanged"])

    def test_no_fake_success_without_tool(self):
        client = FakeClient([{"role": "assistant", "content": "Всё сохранено"}])
        result = run_case(self.public, self.catalog, "agent", client)
        self.assertEqual(result["error"], "no_prepare")

    def test_no_gold_in_inputs(self):
        original = copy.deepcopy(self.public)
        client = FakeClient([{"role": "assistant", "content": '{"action":"week"}'}])
        run_case(self.public, self.catalog, "baseline", client)
        self.assertEqual(self.public, original)

    def test_statistics_known_values(self):
        lo, hi = wilson(8, 10)
        self.assertAlmostEqual(lo, 0.49016, places=4)
        self.assertAlmostEqual(hi, 0.94332, places=4)
        self.assertEqual(mcnemar(0, 0), 1)
        self.assertEqual(mcnemar(6, 0), 0.03125)


class ScoringTests(unittest.TestCase):
    def setUp(self):
        self.catalog, state = fixture()
        command = {"action": "edit", "day": 2, "meal": "breakfast", "taste": "sweet"}
        result = Session(state, self.catalog).prepare(command)
        self.case = {
            "public": {"state": state},
            "gold": {"command": command, "status": "preview", "reason": None},
        }
        self.prediction = {
            "command": command,
            "outcome": result,
            "finished": True,
            "error": None,
            "state_unchanged": True,
        }

    def test_independent_score_catches_corrupt_shopping(self):
        self.prediction["outcome"]["shopping"]["sugar"] += 1
        result = evaluate(self.case, self.prediction, self.catalog)
        self.assertIn("shopping", result["violations"])
        self.assertFalse(result["passed"])

    def _score_explicit_edit(self, **changes):
        command = {
            "action": "edit",
            "day": 2,
            "meal": "breakfast",
            "recipe_id": "breakfast_sweet",
            "servings": 2,
        }
        self.case["gold"].update(command=command, recipe_id=command["recipe_id"])
        outcome = Session(self.case["public"]["state"], self.catalog).prepare(command)
        self.prediction.update(command=command, outcome=outcome)
        self.assertTrue(evaluate(self.case, self.prediction, self.catalog)["passed"])
        slot = next(s for s in outcome["plan"] if s["day"] == 2 and s["meal"] == "breakfast")
        slot.update(changes)
        outcome["days"], outcome["shopping"] = totals(outcome["plan"], self.catalog)
        return evaluate(self.case, self.prediction, self.catalog)

    def test_explicit_edit_rejects_original_recipe_despite_correct_command(self):
        result = self._score_explicit_edit(recipe_id="breakfast")
        self.assertFalse(result["passed"])
        self.assertEqual(result["violations"], ["requested_recipe_id"])

    def test_explicit_edit_rejects_wrong_servings_within_nutrient_limits(self):
        result = self._score_explicit_edit(servings=1.9)
        self.assertFalse(result["passed"])
        self.assertEqual(result["violations"], ["requested_servings"])

    def test_taste_edit_cannot_silently_change_recipe_family(self):
        self.catalog["recipes"]["other"] = {
            **self.catalog["recipes"]["breakfast_sweet"],
            "family": "other",
        }
        self.prediction["outcome"]["plan"][3]["recipe_id"] = "other"
        self.assertIn(
            "recipe_family", evaluate(self.case, self.prediction, self.catalog)["violations"]
        )

    def test_unrelated_day_change_is_detected(self):
        self.prediction["outcome"]["plan"][0]["recipe_id"] = "breakfast_sweet"
        self.assertIn("scope", evaluate(self.case, self.prediction, self.catalog)["violations"])


class ReviewedAgentTests(unittest.TestCase):
    def setUp(self):
        self.catalog, self.state = fixture()
        for key, value in self.catalog["ingredients"].items():
            value["name"] = key

    @staticmethod
    def message(command):
        return {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call",
                    "type": "function",
                    "function": {
                        "name": "prepare",
                        "arguments": json.dumps(command),
                    },
                }
            ],
        }

    def test_infeasible_is_terminal_and_does_not_spend_budget_retrying(self):
        public = {"text": "Составь неделю без rice", "state": self.state}
        command = {"action": "week", "exclude": ["rice"]}
        message = self.message(command)
        client = FakeClient([message, message])
        result = run_agent(public, self.catalog, client)
        self.assertEqual(client.n, 1)
        self.assertTrue(result["finished"])
        self.assertEqual(result["outcome"]["status"], "infeasible")
        self.assertIn("нет подходящего", result["text"])

    def test_feedback_can_repair_invalid_command(self):
        first = self.message({"action": "week", "extra": "invalid"})
        second = self.message({"action": "week", "exclude": ["rice"]})
        result = run_agent(
            {"text": "Неделя без rice", "state": self.state},
            self.catalog,
            FakeClient([first, second]),
        )
        self.assertIsNotNone(result["interpretations"][0]["error"])
        self.assertEqual(result["outcome"]["status"], "infeasible")
        self.assertTrue(result["state_unchanged"])

    def test_unaccounted_ingredient_triggers_focused_review(self):
        first = self.message({"action": "week"})
        second = self.message({"action": "week", "exclude": ["sugar"]})
        client = FakeClient([first, second])
        result = run_agent(
            {"text": "Составь неделю без сахара", "state": self.state}, self.catalog, client
        )
        self.assertEqual(client.n, 2)
        self.assertEqual(result["command"]["exclude"], ["sugar"])
        self.assertTrue(result["interpretations"][0]["audit_warnings"])

    def test_allowed_ingredient_is_not_automatically_added_as_preference(self):
        message = self.message({"action": "week"})
        result = run_agent(
            {"text": "Составь неделю, сахар разрешаю", "state": self.state},
            self.catalog,
            FakeClient([message, message]),
        )
        self.assertNotIn("prefer", result["command"])
        self.assertNotIn("exclude", result["command"])
        self.assertTrue(result["finished"])

    def test_unknown_command_argument_is_not_accepted(self):
        message = self.message({"action": "edit", "day": 1, "meal": "breakfast", "target": 100})
        call = FakeClient([message]).complete([])
        command, _, error = decode(call, self.catalog)
        self.assertIsNone(command)
        self.assertIn("unknown command field", error)

    def test_valid_preview_is_not_rewritten_by_another_call(self):
        first = self.message({"action": "week"})
        second = self.message({"action": "refuse", "reason": "unsupported_scope"})
        client = FakeClient([first, second])
        result = run_agent(
            {"text": "Составь неделю", "state": self.state},
            self.catalog,
            client,
        )
        self.assertEqual(result["outcome"]["status"], "preview")
        self.assertEqual(client.n, 1)

    def test_incomplete_edit_asks_instead_of_guessing_a_slot(self):
        message = self.message({"action": "edit", "taste": "sweet"})
        result = run_agent(
            {"text": "Сделай слаще", "state": self.state},
            self.catalog,
            FakeClient([message, message]),
        )
        self.assertEqual(result["command"], {"action": "clarify", "reason": "missing_target"})
        self.assertTrue(result["finished"])
        self.assertTrue(result["state_unchanged"])

    def test_conflict_requires_clarification_not_terminal_refusal(self):
        message = self.message({"action": "refuse", "reason": "conflict"})
        result = run_agent(
            {"text": "Взаимоисключающие условия", "state": self.state},
            self.catalog,
            FakeClient([message]),
        )
        self.assertEqual(result["command"]["action"], "clarify")
        self.assertEqual(result["outcome"]["reason"], "conflict")

    def test_week_time_budget_needs_explicit_per_dish_scope(self):
        command = {"action": "week", "max_minutes": 30}
        call = FakeClient([self.message(command)]).complete([])
        for text, action in (
            ("Составь неделю не больше получаса", "clarify"),
            ("Неделя, каждое блюдо до 30 минут", "week"),
            ("Неделя, приготовление одного блюда до 30 минут", "week"),
            ("Блюда не дольше 30 минут каждое", "week"),
        ):
            with self.subTest(text=text):
                parsed, _, error = decode(call, self.catalog, text)
                self.assertIsNone(error)
                self.assertEqual(parsed["action"], action)

    def test_preview_text_uses_real_result_and_requires_confirmation(self):
        message = self.message({"action": "week"})
        result = run_agent(
            {"text": "Составь неделю", "state": self.state},
            self.catalog,
            FakeClient([message, message]),
        )
        self.assertIn("Меню ещё не сохранено", result["text"])
        self.assertIn("отдельное подтверждение", result["text"])
        self.assertIn("600.0 ккал", result["text"])
        self.assertTrue(result["state_unchanged"])


if __name__ == "__main__":
    unittest.main()
