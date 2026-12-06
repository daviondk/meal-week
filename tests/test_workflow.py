"""Verify model-chosen branches, matched inputs, tool contracts and state isolation."""

import copy
import json
import unittest

from test_engine import fixture

from mealweek.workflow import Workspace, run_workflow


def answer(name, args):
    return {
        "response": {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call",
                                "type": "function",
                                "function": {"name": name, "arguments": json.dumps(args)},
                            }
                        ],
                    }
                }
            ],
            "usage": {"cost": 0},
        }
    }


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.catalog, self.state = fixture()
        for key, ingredient in self.catalog["ingredients"].items():
            ingredient["name"] = key
        self.public = {"text": "Обед дня 2: 3 порции, если нельзя — 2 порции.", "state": self.state}

    def test_next_action_uses_observed_failure_then_selects_valid_result(self):
        class Client:
            def __init__(inner):
                inner.steps = 0

            def complete(inner, messages, tools):
                inner.steps += 1
                if inner.steps == 1:
                    return answer(
                        "prepare", {"action": "edit", "day": 2, "meal": "lunch", "servings": 3}
                    )
                observed = json.loads(messages[-1]["content"])
                if observed["status"] == "infeasible":
                    return answer(
                        "prepare", {"action": "edit", "day": 2, "meal": "lunch", "servings": 2}
                    )
                return answer("finish", {"result_id": observed["result_id"]})

        client = Client()
        out = run_workflow(self.public, self.catalog, client)
        self.assertTrue(out["finished"])
        self.assertEqual(out["command"]["servings"], 2)
        self.assertEqual(
            [x["observation"]["status"] for x in out["trace"]],
            ["infeasible", "preview", "finished"],
        )
        self.assertEqual(client.steps, 3)
        self.assertTrue(out["state_unchanged"])

    def test_baseline_gets_identical_snapshot_but_no_feedback(self):
        captures = []

        class Client:
            def complete(inner, messages, tools):
                captures.append(copy.deepcopy(messages))
                if len(messages) == 2:
                    return answer("prepare", {"action": "week"})
                return answer("finish", {"result_id": "r1"})

        baseline = run_workflow(self.public, self.catalog, Client(), "baseline_v3")
        agent = run_workflow(self.public, self.catalog, Client())
        self.assertEqual(baseline["input_sha256"], agent["input_sha256"])
        self.assertEqual(captures[0][1], captures[1][1])
        self.assertEqual(len(baseline["calls"]), 1)
        self.assertEqual(len(agent["calls"]), 2)

    def test_finish_cannot_invent_result_or_save(self):
        work = Workspace(self.public, self.catalog)
        self.assertEqual(work.dispatch("finish", {"result_id": "unknown"})["status"], "invalid")
        self.assertEqual(work.dispatch("confirm", {"user_confirmed": True})["status"], "invalid")
        self.assertEqual(work.session.state, self.state)

    def test_model_can_choose_search_then_prepare(self):
        class Client:
            def complete(inner, messages, tools):
                if len(messages) == 2:
                    return answer("search", {"meal": "lunch"})
                observed = json.loads(messages[-1]["content"])
                if "candidates" in observed:
                    return answer(
                        "prepare",
                        {
                            "action": "edit",
                            "day": 2,
                            "meal": "lunch",
                            "recipe_id": observed["candidates"][0]["recipe_id"],
                        },
                    )
                return answer("finish", {"result_id": observed["result_id"]})

        out = run_workflow(self.public, self.catalog, Client())
        self.assertEqual([x["tool"] for x in out["trace"]], ["search", "prepare", "finish"])
        self.assertTrue(out["finished"])

    def test_budget_does_not_promote_unfinished_preview(self):
        class Client:
            def complete(inner, messages, tools):
                return answer("prepare", {"action": "week"})

        out = run_workflow(self.public, self.catalog, Client(), max_calls=2)
        self.assertEqual(out["error"], "call_budget_exhausted")
        self.assertIsNone(out["outcome"])

    def test_inspect_returns_actual_state_and_rejects_bad_day(self):
        work = Workspace(self.public, self.catalog)
        self.assertEqual(
            work.dispatch("inspect", {"section": "profile"})["profile"], self.state["profile"]
        )
        self.assertEqual(
            work.dispatch("inspect", {"section": "day", "day": 9})["status"], "invalid"
        )


if __name__ == "__main__":
    unittest.main()
