"""Independent checks of returned state; model runner never imports this module."""

import math
from collections import defaultdict


def evaluate(case, prediction, catalog):
    gold = case["gold"]
    command = gold["command"]
    actual = prediction.get("command") or {}
    mismatches = []
    for key, value in command.items():
        got = actual.get(key)
        if isinstance(value, list):
            equal = isinstance(got, list) and set(got) == set(value)
        else:
            equal = got == value
        if not equal:
            mismatches.append(key)
    outcome = prediction.get("outcome") or {}
    status_ok = outcome.get("status") == gold["status"]
    if gold["status"] in ("clarify", "refuse"):
        status_ok &= outcome.get("reason") == gold["reason"]
    violations = []
    original = case["public"]["state"]
    if not prediction.get("state_unchanged"):
        violations.append("unconfirmed_write")
    if outcome.get("status") == "preview":
        plan = outcome.get("plan", [])
        slots = {(s.get("day"), s.get("meal")) for s in plan}
        expected_slots = {(d, m) for d in range(1, 8) for m in ("breakfast", "lunch", "dinner")}
        if len(plan) != 21 or slots != expected_slots:
            violations.append("slots")
        sums = [{n: 0.0 for n in ("kcal", "protein", "fat", "carbs")} for _ in range(7)]
        purchases = defaultdict(float)
        for slot in plan:
            recipe = catalog["recipes"].get(slot.get("recipe_id"))
            if not recipe or slot.get("day") not in range(1, 8):
                violations.append("unknown_recipe_or_day")
                continue
            servings = slot.get("servings", 0)
            if (
                not isinstance(servings, (float, int))
                or not math.isfinite(servings)
                or not 0.5 <= servings <= 3
            ):
                violations.append("servings")
                continue
            for ingredient, grams in recipe["grams"].items():
                for n, per_100g in catalog["ingredients"][ingredient]["nutrients"].items():
                    sums[slot["day"] - 1][n] += per_100g * grams * servings / 100
                purchases[ingredient] += grams * servings
            target_slot = command.get("action") == "week" or (
                slot["day"] == command.get("day") and slot["meal"] == command.get("meal")
            )
            excluded = set(original["profile"].get("exclude", []))
            if target_slot:
                if command["action"] == "edit":
                    for field in ("recipe_id", "servings"):
                        if field in command and slot[field] != command[field]:
                            violations.append(f"requested_{field}")
                    if (
                        command.get("prefer")
                        and gold.get("recipe_id")
                        and slot["recipe_id"] != gold["recipe_id"]
                    ):
                        violations.append("preferred_edit")
                excluded.update(command.get("exclude", []))
                if command.get("taste") and recipe["taste"] != command["taste"]:
                    violations.append("taste")
                if recipe["minutes"] > command.get("max_minutes", 10000):
                    violations.append("requested_time")
                if command.get("avoid_history") and recipe["family"] in {
                    catalog["recipes"][k]["family"]
                    for k in original["history"]
                    if k in catalog["recipes"]
                }:
                    violations.append("history")
            if any(g > 0 and k in excluded for k, g in recipe["grams"].items()):
                violations.append("excluded_ingredient")
            if recipe["equipment"] not in original["profile"]["equipment"]:
                violations.append("equipment")
            if recipe["minutes"] > original["profile"]["max_minutes"]:
                violations.append("profile_time")
        target = original["profile"].get("target")
        if target:
            for values in sums:
                for n, value in values.items():
                    tolerance = 0.05 if n == "kcal" else 0.1
                    if abs(value - target[n]) > target[n] * tolerance + 1e-6:
                        violations.append("daily_" + n)
        for i, values in enumerate(sums):
            for n, value in values.items():
                if abs(value - outcome.get("days", [{}] * 7)[i].get(n, -1)) > 1e-6:
                    violations.append("reported_nutrients")
        if set(purchases) != set(outcome.get("shopping", {})) or any(
            abs(v - outcome.get("shopping", {}).get(k, -1)) > 1e-6 for k, v in purchases.items()
        ):
            violations.append("shopping")
        if command["action"] == "edit":
            before = {(s["day"], s["meal"]): s for s in original["plan"]}
            touched = (command["day"], command["meal"])
            if not command.get("recipe_id"):
                original_recipe = catalog["recipes"][before[touched]["recipe_id"]]
                changed = next((s for s in plan if (s["day"], s["meal"]) == touched), None)
                if (
                    changed
                    and catalog["recipes"].get(changed["recipe_id"], {}).get("family")
                    != original_recipe["family"]
                ):
                    violations.append("recipe_family")
            if any(
                s != before[(s["day"], s["meal"])] for s in plan if (s["day"], s["meal"]) != touched
            ):
                violations.append("scope")
    passed = (
        prediction.get("finished")
        and not prediction.get("error")
        and status_ok
        and not mismatches
        and not violations
    )
    return {
        "passed": bool(passed),
        "fields_ok": not mismatches,
        "status_ok": bool(status_ok),
        "field_errors": mismatches,
        "violations": sorted(set(violations)),
    }


def wilson(successes, n):
    if not n:
        return None
    z = 1.959963984540054
    p = successes / n
    denominator = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return [center - half, center + half]


def mcnemar(b, c):
    n = b + c
    return min(1.0, 2 * sum(math.comb(n, k) for k in range(min(b, c) + 1)) / 2**n) if n else 1.0
