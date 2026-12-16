"""Shared deterministic executor; no access to scenario labels or model APIs."""

import copy
import hashlib
import itertools
import json
import math
from collections import Counter, defaultdict

NUTRIENTS = ("kcal", "protein", "fat", "carbs")
TOLERANCE = {"kcal": 0.05, "protein": 0.1, "fat": 0.1, "carbs": 0.1}
MEALS = ("breakfast", "lunch", "dinner")
COMMAND_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["edit", "week", "clarify", "refuse"]},
        "day": {"type": "integer", "minimum": 1, "maximum": 7},
        "meal": {"type": "string", "enum": list(MEALS)},
        "taste": {"type": "string", "enum": ["sweet", "hot", "sour", "neutral"]},
        "exclude": {"type": "array", "items": {"type": "string"}},
        "prefer": {"type": "array", "items": {"type": "string"}},
        "recipe_id": {"type": "string"},
        "max_minutes": {"type": "integer", "minimum": 1},
        "avoid_history": {"type": "boolean"},
        "servings": {"type": "number", "minimum": 0.5, "maximum": 3},
        "reason": {
            "type": "string",
            "enum": [
                "missing_target",
                "missing_time_scope",
                "missing_profile",
                "conflict",
                "medical",
                "unsupported_recipe",
                "unsupported_scope",
                "locked",
                "confirmation",
            ],
        },
    },
    "required": ["action"],
    "additionalProperties": False,
}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def validate_command(command, ingredients):
    if not isinstance(command, dict):
        raise ValueError("command must be an object")
    for key in command:
        if key not in COMMAND_SCHEMA["properties"]:
            raise ValueError("unknown command field: " + key)
    if command.get("action") not in ("edit", "week", "clarify", "refuse"):
        raise ValueError("unknown action")
    for key, schema in COMMAND_SCHEMA["properties"].items():
        if key not in command:
            continue
        v = command[key]
        kind = schema["type"]
        valid = {
            "string": isinstance(v, str),
            "boolean": isinstance(v, bool),
            "integer": type(v) is int,
            "number": type(v) in (int, float),
            "array": isinstance(v, list) and all(isinstance(x, str) for x in v)
            if isinstance(v, list)
            else False,
        }[kind]
        if not valid:
            raise ValueError("invalid type: " + key)
        if "enum" in schema and v not in schema["enum"]:
            raise ValueError("unknown value: " + key)
        if kind in ("integer", "number"):
            if not math.isfinite(v) or v < schema.get("minimum", v) or v > schema.get("maximum", v):
                raise ValueError("out of range: " + key)
    for key in ("exclude", "prefer"):
        if any(x not in ingredients for x in command.get(key, [])):
            raise ValueError("unknown ingredient in " + key)
    if command["action"] == "edit" and not {"day", "meal"} <= command.keys():
        raise ValueError("edit requires day and meal")
    if command["action"] in ("clarify", "refuse") and "reason" not in command:
        raise ValueError("response requires a reason")


def nutrition(recipe, ingredients, servings=1):
    return {
        n: sum(ingredients[k]["nutrients"][n] * g / 100 for k, g in recipe["grams"].items())
        * servings
        for n in NUTRIENTS
    }


def totals(plan, catalog):
    days = [{n: 0.0 for n in NUTRIENTS} for _ in range(7)]
    shopping = defaultdict(float)
    for slot in plan:
        r = catalog["recipes"][slot["recipe_id"]]
        for n, value in nutrition(r, catalog["ingredients"], slot["servings"]).items():
            days[slot["day"] - 1][n] += value
        for k, g in r["grams"].items():
            shopping[k] += g * slot["servings"]
    return days, dict(shopping)


def within(values, target):
    return all(abs(values[n] - target[n]) <= target[n] * TOLERANCE[n] + 1e-8 for n in NUTRIENTS)


class Session:
    """One isolated user snapshot; prepare never changes saved menu or purchases."""

    def __init__(self, state, catalog):
        self.state = copy.deepcopy(state)
        self.catalog = catalog
        self.preview = None
        self.operations = {}

    def search(self, exclude=None, meal=None, taste=None):
        forbidden = set(exclude or []) | set(self.state["profile"].get("exclude", []))
        return [
            {
                "recipe_id": k,
                "name": r["name"],
                "taste": r["taste"],
                "minutes": r["minutes"],
                "grams": r["grams"],
            }
            for k, r in self.catalog["recipes"].items()
            if not forbidden.intersection(k for k, g in r["grams"].items() if g > 0)
            and (meal is None or r["meal"] == meal)
            and (taste is None or r["taste"] == taste)
        ]

    def prepare(self, command):
        self.preview = None
        try:
            validate_command(command, self.catalog["ingredients"])
        except ValueError as exc:
            return {"status": "invalid", "error": str(exc)}
        if command["action"] in ("clarify", "refuse"):
            return {"status": command["action"], "reason": command["reason"]}
        if not self.state["profile"].get("target"):
            return {"status": "clarify", "reason": "missing_profile"}
        if command["action"] == "week" and any(s.get("cooked") for s in self.state["plan"]):
            return {"status": "refuse", "reason": "locked"}
        profile = self.state["profile"]
        recent_families = {
            self.catalog["recipes"][k]["family"]
            for k in self.state.get("history", [])
            if k in self.catalog["recipes"]
        }
        excluded = set(profile.get("exclude", [])) | set(command.get("exclude", []))
        max_minutes = min(profile.get("max_minutes", 60), command.get("max_minutes", 60))
        candidates = []
        for key, r in self.catalog["recipes"].items():
            if excluded.intersection(k for k, g in r["grams"].items() if g > 0):
                continue
            if r["minutes"] > max_minutes or r["equipment"] not in profile["equipment"]:
                continue
            if command.get("avoid_history") and r["family"] in recent_families:
                continue
            if command.get("recipe_id") and key != command["recipe_id"]:
                continue
            if command.get("taste") and command["taste"] != r["taste"]:
                continue
            candidates.append(key)
        preferred = set(command.get("prefer", []))
        candidates.sort(
            key=lambda k: (-len(preferred.intersection(self.catalog["recipes"][k]["grams"])), k)
        )
        if command["action"] == "edit":
            plan = copy.deepcopy(self.state["plan"])
            slot = next(
                s for s in plan if s["day"] == command["day"] and s["meal"] == command["meal"]
            )
            if slot.get("cooked"):
                return {"status": "refuse", "reason": "locked"}
            original = self.catalog["recipes"][slot["recipe_id"]]
            # Taste edits stay in the same authored recipe family; explicit replacement may differ.
            candidates = [
                k
                for k in candidates
                if self.catalog["recipes"][k]["meal"] == slot["meal"]
                and (
                    "recipe_id" in command
                    or self.catalog["recipes"][k]["family"] == original["family"]
                )
            ]
            candidates.sort(
                key=lambda k: (
                    -len(
                        preferred.intersection(
                            ingredient
                            for ingredient, grams in self.catalog["recipes"][k]["grams"].items()
                            if grams > original["grams"].get(ingredient, 0)
                        )
                    ),
                    sum(
                        abs(
                            self.catalog["recipes"][k]["grams"].get(i, 0)
                            - original["grams"].get(i, 0)
                        )
                        for i in set(original["grams"]) | set(self.catalog["recipes"][k]["grams"])
                    ),
                    k,
                )
            )
            for key in candidates:
                slot.update(recipe_id=key, servings=command.get("servings", slot["servings"]))
                days, shopping = totals(plan, self.catalog)
                if within(days[command["day"] - 1], profile["target"]):
                    return self._preview(plan, days, shopping, command)
            return {"status": "infeasible", "reason": "no_valid_edit", "candidates": candidates}
        choices = [
            [k for k in candidates if self.catalog["recipes"][k]["meal"] == m] for m in MEALS
        ]
        feasible = []
        servings = command.get("servings", 2)
        for keys in itertools.product(*choices):
            values = {
                n: sum(
                    nutrition(self.catalog["recipes"][k], self.catalog["ingredients"], servings)[n]
                    for k in keys
                )
                for n in NUTRIENTS
            }
            if within(values, profile["target"]):
                feasible.append(keys)
        if not feasible:
            return {
                "status": "infeasible",
                "reason": "no_valid_week",
                "candidate_count": len(candidates),
            }
        counts = Counter()
        family_counts = Counter()
        plan = []
        for day in range(1, 8):
            keys = min(
                feasible,
                key=lambda ks: (
                    sum(family_counts[self.catalog["recipes"][k]["family"]] for k in ks),
                    sum(counts[k] for k in ks),
                    -sum(
                        len(preferred.intersection(self.catalog["recipes"][k]["grams"])) for k in ks
                    ),
                    ks,
                ),
            )
            for m, k in zip(MEALS, keys, strict=True):
                plan.append(
                    {"day": day, "meal": m, "recipe_id": k, "servings": servings, "cooked": False}
                )
                counts[k] += 1
                family_counts[self.catalog["recipes"][k]["family"]] += 1
        days, shopping = totals(plan, self.catalog)
        return self._preview(plan, days, shopping, command)

    def _preview(self, plan, days, shopping, command):
        value = {
            "status": "preview",
            "plan": plan,
            "days": days,
            "shopping": shopping,
            "base_version": self.state["version"],
            "command": command,
        }
        value["preview_id"] = digest(value)[:16]
        self.preview = value
        return copy.deepcopy(value)

    def confirm(self, preview_id, version, operation_id, *, user_confirmed=False):
        """Confirmation is supplied by trusted UI, never accepted from LLM output."""
        if not user_confirmed:
            return {"status": "confirmation_required"}
        if operation_id in self.operations:
            previous = self.operations[operation_id]
            if previous["request"] != (preview_id, version):
                return {"status": "operation_conflict"}
            return copy.deepcopy(previous["result"])
        if not self.preview or self.preview["preview_id"] != preview_id:
            return {"status": "unknown_preview"}
        if version != self.state["version"] or version != self.preview["base_version"]:
            return {"status": "conflict"}
        # Replace one whole snapshot: exceptions before this assignment cannot leave partial writes.
        self.state = {
            **self.state,
            "plan": copy.deepcopy(self.preview["plan"]),
            "shopping": copy.deepcopy(self.preview["shopping"]),
            "version": version + 1,
        }
        result = {"status": "saved", "version": self.state["version"]}
        self.operations[operation_id] = {"request": (preview_id, version), "result": result}
        self.preview = None
        return copy.deepcopy(result)
