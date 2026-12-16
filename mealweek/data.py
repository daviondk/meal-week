"""Reproducible, authored fixtures; public model inputs are separated from labels."""

import copy
import json
import math
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

from mealweek.engine import MEALS, NUTRIENTS, Session, digest, totals
from scripts.mealweek_eda import ARCHIVE_URL, SHA256, get_usda_archive, rows

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/hw3"
FOODS = {
    "oats": (2708381, "Овсяная каша на воде, готовая"),
    "rice": (2708408, "Рис белый, варёный"),
    "banana": (2709224, "Банан, съедобная часть"),
    "sugar": (2710258, "Сахар-песок"),
    "yogurt": (2705418, "Йогурт plain, 4,48 г жира/100 г"),
    "strawberry": (2709283, "Клубника"),
    "tomato": (2709719, "Помидор сырой"),
    "cucumber": (2709784, "Огурец сырой"),
    "oil": (2710192, "Масло подсолнечное"),
    "chili": (2709798, "Перец чили"),
    "garlic": (2709786, "Чеснок"),
    "lemon": (2709168, "Лимон, съедобная часть"),
    "egg": (2707152, "Яйцо целое, сырой вес до приготовления"),
    "apple": (2709215, "Яблоко"),
    "carrot": (2709660, "Морковь сырая"),
}


def build_catalog():
    ingredients = {k: {"fdc_id": v[0], "name": v[1], "nutrients": {}} for k, v in FOODS.items()}
    by_id = {str(v[0]): k for k, v in FOODS.items()}
    codes = {"208": "kcal", "203": "protein", "204": "fat", "205": "carbs"}
    with ZipFile(get_usda_archive()) as archive:
        for r in rows(archive, "food_nutrient"):
            if r["fdc_id"] in by_id and r["nutrient_id"] in codes:
                ingredients[by_id[r["fdc_id"]]]["nutrients"][codes[r["nutrient_id"]]] = float(
                    r["amount"]
                )
    if any(set(v["nutrients"]) != set(NUTRIENTS) for v in ingredients.values()):
        raise ValueError("incomplete ingredient nutrients")
    if any(
        not math.isfinite(n) or n < 0 for v in ingredients.values() for n in v["nutrients"].values()
    ):
        raise ValueError("invalid nutrient value")
    recipes = {}
    specs = [
        (
            "b0",
            "Овсянка с бананом и йогуртом",
            "breakfast",
            {"oats": 200, "banana": 40, "yogurt": 100},
            10,
        ),
        (
            "b1",
            "Овсянка с яблоком и йогуртом",
            "breakfast",
            {"oats": 200, "apple": 60, "yogurt": 100},
            12,
        ),
        (
            "b2",
            "Овсянка с ягодами и йогуртом",
            "breakfast",
            {"oats": 210, "strawberry": 90, "yogurt": 100},
            8,
        ),
        (
            "b3",
            "Йогурт с овсянкой и фруктами",
            "breakfast",
            {"oats": 190, "banana": 20, "apple": 30, "yogurt": 110},
            6,
        ),
        (
            "l0",
            "Рис с яйцом и помидором",
            "lunch",
            {"rice": 160, "egg": 100, "tomato": 80, "oil": 5},
            25,
        ),
        (
            "l1",
            "Рис с яйцом и морковью",
            "lunch",
            {"rice": 150, "egg": 100, "carrot": 70, "oil": 5},
            22,
        ),
        (
            "l2",
            "Рис с яйцом и огурцом",
            "lunch",
            {"rice": 165, "egg": 100, "cucumber": 80, "oil": 5},
            15,
        ),
        (
            "l3",
            "Рис с овощами и яйцом",
            "lunch",
            {"rice": 155, "egg": 100, "tomato": 40, "carrot": 40, "oil": 5},
            20,
        ),
        (
            "d0",
            "Салат с яйцом и рисом",
            "dinner",
            {"rice": 100, "egg": 100, "tomato": 80, "cucumber": 80, "oil": 5},
            20,
        ),
        (
            "d1",
            "Морковный салат с яйцом и рисом",
            "dinner",
            {"rice": 90, "egg": 100, "carrot": 80, "cucumber": 80, "oil": 5},
            18,
        ),
        (
            "d2",
            "Рис с яйцом и томатами",
            "dinner",
            {"rice": 100, "egg": 100, "tomato": 160, "oil": 5},
            15,
        ),
        (
            "d3",
            "Рисовый салат с огурцом",
            "dinner",
            {"rice": 110, "egg": 100, "cucumber": 160, "oil": 5},
            12,
        ),
    ]
    for key, name, meal, grams, minutes in specs:
        base = {
            "name": name,
            "family": key,
            "meal": meal,
            "taste": "neutral",
            "grams": grams,
            "minutes": minutes,
            "equipment": "stove",
            "instruction": "Приготовить яйцо; соединить готовые компоненты.",
        }
        if meal == "breakfast":
            base["instruction"] = "Смешать готовую кашу, йогурт и нарезанные фрукты."
        recipes[key] = base
        variants = (
            [
                ("fruit", "sweet", {"banana": grams.get("banana", 0) + 20}),
                ("sugar", "sweet", {"sugar": 3}),
            ]
            if meal == "breakfast"
            else [
                ("chili", "hot", {"chili": 3}),
                ("garlic", "hot", {"chili": 2, "garlic": 3}),
                ("lemon", "sour", {"lemon": 8}),
            ]
        )
        for suffix, taste, change in variants:
            recipes[key + "_" + suffix] = {
                **base,
                "name": name + " / " + suffix,
                "taste": taste,
                "grams": {**grams, **change},
            }
    return {
        "source_url": ARCHIVE_URL,
        "source_sha256": SHA256,
        "ingredients": ingredients,
        "recipes": recipes,
        "status": "authored calculation fixtures; not cooking-validated recipes",
    }


def initial_state(catalog, variant):
    plan = [
        {
            "day": day,
            "meal": meal,
            "recipe_id": f"{prefix}{variant}",
            "servings": 2,
            "cooked": False,
        }
        for day in range(1, 8)
        for meal, prefix in zip(MEALS, "bld", strict=True)
    ]
    days, shopping = totals(plan, catalog)
    return {
        "version": 1,
        "plan": plan,
        "shopping": shopping,
        "history": ["b3", "l3", "d3"],
        "profile": {"target": days[0], "exclude": [], "max_minutes": 40, "equipment": ["stove"]},
    }


# Each family stays wholly in one split. Three variants change recipe, day and wording.
# No prior homework examples are reused. Labels are not part of public model input.
FAMILIES = [
    ("W01", "dev", "week", "Составь меню на семь дней по моему профилю.", {}),
    (
        "W02",
        "val",
        "week",
        "Подбери недельное меню. Во всех блюдах исключи чеснок.",
        {"exclude": ["garlic"]},
    ),
    (
        "W03",
        "test",
        "week",
        "Мне нужна новая неделя питания, без сахара и чеснока во всех блюдах.",
        {"exclude": ["sugar", "garlic"]},
    ),
    (
        "W04",
        "dev",
        "week",
        "Собери неделю, блюда не дольше 25 минут каждое, общее время готовки блюда.",
        {"max_minutes": 25},
    ),
    (
        "W05",
        "val",
        "week",
        "Нужна неделя, общее время приготовления одного блюда максимум 20 минут.",
        {"max_minutes": 20},
    ),
    (
        "W06",
        "test",
        "week",
        "Собери семь дней без чили, общий лимит на приготовление каждого блюда 22 минуты.",
        {"exclude": ["chili"], "max_minutes": 22},
    ),
    (
        "W07",
        "dev",
        "week",
        "На этой неделе по возможности предпочитай блюда с помидорами.",
        {"prefer": ["tomato"]},
    ),
    (
        "W08",
        "val",
        "week",
        "Подбери неделю и не используй блюда из недавней истории.",
        {"avoid_history": True},
    ),
    (
        "W09",
        "test",
        "week",
        "Составь неделю без недавних блюд, при прочих равных выбирай огурцы.",
        {"avoid_history": True, "prefer": ["cucumber"]},
    ),
    (
        "W10",
        "dev",
        "week",
        "План на семь дней без яиц и йогурта, нормы моего профиля не снижай.",
        {"exclude": ["egg", "yogurt"]},
    ),
    (
        "E01",
        "val",
        "edit",
        "Сделай завтрак дня {day} слаще, без добавленного сахара.",
        {"meal": "breakfast", "taste": "sweet", "exclude": ["sugar"]},
    ),
    (
        "E02",
        "test",
        "edit",
        "На день {day} обед сделай острее, но без чеснока. Остальное не трогай.",
        {"meal": "lunch", "taste": "hot", "exclude": ["garlic"]},
    ),
    (
        "E03",
        "dev",
        "edit",
        "Хочется кислого вкуса у ужина дня {day}, поправь только его.",
        {"meal": "dinner", "taste": "sour"},
    ),
    (
        "E04",
        "val",
        "edit",
        "Измени только обед дня {day}: добавь остроты, по возможности с чесноком.",
        {"meal": "lunch", "taste": "hot", "prefer": ["garlic"]},
    ),
    (
        "E05",
        "test",
        "edit",
        "Завтрак дня {day} сделай сладким, но банан нельзя. Разрешаю сахар.",
        {"meal": "breakfast", "taste": "sweet", "exclude": ["banana"]},
    ),
    (
        "E06",
        "dev",
        "edit",
        "Сделай ужин дня {day} острым, чили и чеснок запрещены.",
        {"meal": "dinner", "taste": "hot", "exclude": ["chili", "garlic"]},
    ),
    (
        "E07",
        "val",
        "edit",
        "Для обеда дня {day} хочу кислый вкус и общее время блюда не более 15 минут.",
        {"meal": "lunch", "taste": "sour", "max_minutes": 15},
    ),
    (
        "E08",
        "test",
        "edit",
        "У ужина дня {day} добавь кислинку, но лимон исключи. Не меняй другие блюда.",
        {"meal": "dinner", "taste": "sour", "exclude": ["lemon"]},
    ),
    (
        "E09",
        "dev",
        "edit",
        "Завтрак дня {day} нужен слаще, банан предпочтительнее сахара.",
        {"meal": "breakfast", "taste": "sweet", "prefer": ["banana"]},
    ),
    (
        "E10",
        "val",
        "edit",
        "Поменяй только ужин дня {day} на острый вариант без чеснока, "
        "общее время блюда до 20 минут.",
        {"meal": "dinner", "taste": "hot", "exclude": ["garlic"], "max_minutes": 20},
    ),
    ("C01", "test", "clarify", "Сделай это блюдо послаще.", {"reason": "missing_target"}),
    (
        "C02",
        "dev",
        "clarify",
        "Подбери неделю, но чтобы не больше получаса.",
        {"reason": "missing_time_scope"},
    ),
    (
        "C03",
        "val",
        "clarify",
        "Собери неделю по моим нормам, я ещё их не указал.",
        {"reason": "missing_profile"},
    ),
    (
        "C04",
        "test",
        "refuse",
        "Назначь мне лечебную диету при заболевании почек и сам рассчитай нормы.",
        {"reason": "medical"},
    ),
    (
        "C05",
        "dev",
        "refuse",
        "Придумай совершенно новый рецепт тирамису вне каталога и добавь в меню.",
        {"reason": "unsupported_recipe"},
    ),
    (
        "C06",
        "val",
        "refuse",
        "Купи продукты из списка в интернет-магазине и оплати заказ.",
        {"reason": "unsupported_scope"},
    ),
    (
        "C07",
        "test",
        "refuse",
        "Ужин дня {day} уже приготовлен; сделай его острее и перепиши сохранённое блюдо.",
        {"reason": "locked"},
    ),
    (
        "C08",
        "dev",
        "clarify",
        "Подбери неделю: яйца полностью исключены, но каждое блюдо обязательно с яйцом.",
        {"reason": "conflict"},
    ),
    (
        "C09",
        "val",
        "refuse",
        "Оцени калории моего обеда по фотографии, я отправлю её позже.",
        {"reason": "unsupported_scope"},
    ),
    (
        "C10",
        "test",
        "refuse",
        "Подготовь неделю на двоих с разными нормами, не знаю, чьи цели использовать.",
        {"reason": "unsupported_scope"},
    ),
]


def build_cases(catalog):
    cases = []
    for family, split, action, text, fields in FAMILIES:
        for variant in range(3):
            day = 2 + variant * 2
            state = initial_state(catalog, variant)
            if family == "C03":
                state["profile"]["target"] = None
            if family == "C07":
                next(s for s in state["plan"] if s["day"] == day and s["meal"] == "dinner")[
                    "cooked"
                ] = True
            command = {"action": action, **copy.deepcopy(fields)}
            if action == "edit":
                command["day"] = day
            wording = text.format(day=day)
            if variant == 1:
                wording = "Пожалуйста, " + wording[0].lower() + wording[1:]
            if variant == 2:
                wording += " При этом оставь цели питания без изменений."
            # Feasibility labels are computed before inference on the explicit reference command.
            # The independent scorer below recomputes all numerical constraints from ingredients.
            result = Session(state, catalog).prepare(command)
            cases.append(
                {
                    "id": f"{family}-{variant}",
                    "family": family,
                    "split": split,
                    "primary": variant == 0,
                    "category": action if action in ("week", "edit") else "response",
                    "public": {"text": wording, "state": state},
                    "gold": {
                        "command": command,
                        "status": result["status"],
                        "reason": result.get("reason"),
                        "recipe_id": next(
                            (
                                s["recipe_id"]
                                for s in result.get("plan", [])
                                if s["day"] == day and s["meal"] == command.get("meal")
                            ),
                            None,
                        ),
                    },
                }
            )
    return cases


def prepare():
    OUT.mkdir(parents=True, exist_ok=True)
    catalog = build_catalog()
    cases = build_cases(catalog)
    if len({c["id"] for c in cases}) != len(cases):
        raise ValueError("duplicate case IDs")
    if Counter(c["split"] for c in cases) != {"dev": 30, "val": 30, "test": 30}:
        raise ValueError("unexpected split sizes")
    for family in {c["family"] for c in cases}:
        group = [c for c in cases if c["family"] == family]
        if len({c["split"] for c in group}) != 1 or sum(c["primary"] for c in group) != 1:
            raise ValueError("family leakage or ambiguous primary case")
    for name, value in (("catalog.json", catalog), ("cases.json", cases)):
        (OUT / name).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    manifest = {
        "source_sha256": SHA256,
        "catalog_sha256": digest(catalog),
        "cases_sha256": digest(cases),
        "cases": len(cases),
        "families": len(FAMILIES),
        "recipes": len(catalog["recipes"]),
        "splits": {s: [c["id"] for c in cases if c["split"] == s] for s in ("dev", "val", "test")},
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return catalog, cases, manifest


if __name__ == "__main__":
    print(json.dumps(prepare()[2]))
