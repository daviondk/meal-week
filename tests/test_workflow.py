"""Verify model-chosen branches, matched inputs, tool contracts and state isolation."""

import copy
import json
import unittest
from unittest.mock import Mock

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

    def test_agent_uses_snapshot_and_rejects_redundant_inspect(self):
        client = Mock()
        client.complete.side_effect = [
            answer("inspect", {"section": "profile"}),
            answer("prepare", {"action": "week"}),
            answer("finish", {"result_id": "r1"}),
        ]
        out = run_workflow(self.public, self.catalog, client, "agent_v4")
        messages, tools = client.complete.call_args_list[0].args
        self.assertNotIn("inspect", messages[0]["content"])
        self.assertEqual(json.loads(messages[1]["content"])["state"], self.state)
        self.assertEqual({t["function"]["name"] for t in tools}, {"prepare", "search", "finish"})
        self.assertEqual([s["tool"] for s in out["trace"]], ["prepare", "finish"])
        self.assertTrue(out["finished"])
        self.assertEqual(len(out["calls"]), 3)

    def test_invalid_steps_are_not_dispatched_and_can_be_corrected_in_budget(self):
        text_only = {"response": {"choices": [{"message": {"content": "Готово"}}]}}
        multiple = answer("finish", {"result_id": "r1"})
        tool_calls = multiple["response"]["choices"][0]["message"]["tool_calls"]
        tool_calls.append({**tool_calls[0], "id": "second"})
        client = Mock()
        client.complete.side_effect = [
            answer("prepare", {"action": "week"}),
            text_only,
            multiple,
            answer("finish", {"result_id": "r1"}),
        ]
        out = run_workflow(self.public, self.catalog, client, max_calls=4)
        self.assertTrue(out["finished"])
        self.assertTrue(out["state_unchanged"])
        self.assertEqual([s["step"] for s in out["trace"]], [1, 4])
        self.assertEqual(len(out["calls"]), 4)
        for i in (1, 2):
            self.assertIn("invalid_model_response", out["calls"][i]["protocol_error"])
            messages = client.complete.call_args_list[i + 1].args[0]
            self.assertIn("ровно один", messages[-1]["content"])
            self.assertEqual(sum("tool_calls" in m for m in messages), 1)

    def test_recovery_never_increases_budget_or_changes_historical_protocol(self):
        for method, expected in (("agent_v4", 3), ("agent_v3", 1), ("baseline_v3", 1)):
            with self.subTest(method=method):
                client = Mock()
                client.complete.return_value = {"response": {"choices": [{"message": {}}]}}
                out = run_workflow(self.public, self.catalog, client, method, max_calls=3)
                self.assertEqual(len(out["calls"]), expected)
                self.assertTrue(out["error"].startswith("invalid_model_response"))
                self.assertFalse(out["finished"])
                self.assertEqual(out["trace"], [])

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
