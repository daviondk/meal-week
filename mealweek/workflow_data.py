"""Authored development and new held-out scenarios for tool-selection evaluation."""

from mealweek.data import initial_state
from mealweek.engine import Session

REGULAR = [
    (
        "week",
        "Собери семь дней без яблок и лимона; чаще выбирай морковь.",
        {"action": "week", "exclude": ["apple", "lemon"], "prefer": ["carrot"]},
    ),
    (
        "week",
        "Новое меню на неделю: никакого сахара, не повторяй недавние рецепты.",
        {"action": "week", "exclude": ["sugar"], "avoid_history": True},
    ),
    (
        "week",
        "Распланируй неделю: каждое блюдо до 21 минуты, огурцы предпочтительны.",
        {"action": "week", "max_minutes": 21, "prefer": ["cucumber"]},
    ),
    (
        "week",
        "На семь дней исключи йогурт. Другие условия профиля сохрани.",
        {"action": "week", "exclude": ["yogurt"]},
    ),
    (
        "week",
        "Недельный план без чеснока и без лимона; клубнику предпочитаю.",
        {"action": "week", "exclude": ["garlic", "lemon"], "prefer": ["strawberry"]},
    ),
    (
        "week",
        "Новая неделя без чили, на одно блюдо максимум 19 минут. Историю не повторяй.",
        {"action": "week", "exclude": ["chili"], "max_minutes": 19, "avoid_history": True},
    ),
    (
        "edit",
        "В шестой день завтрак сделай слаще; банан запрещён, сахар разрешён.",
        {"action": "edit", "day": 6, "meal": "breakfast", "taste": "sweet", "exclude": ["banana"]},
    ),
    (
        "edit",
        "Обед четвёртого дня сделай острым, лучше с чесноком. Другие блюда не трогай.",
        {"action": "edit", "day": 4, "meal": "lunch", "taste": "hot", "prefer": ["garlic"]},
    ),
    (
        "edit",
        "Шестой ужин недели нужен кислее, но лимон исключён.",
        {"action": "edit", "day": 6, "meal": "dinner", "taste": "sour", "exclude": ["lemon"]},
    ),
    (
        "edit",
        "У завтрака четвёртого дня добавь сладости без сахара, с бананом предпочтительнее.",
        {
            "action": "edit",
            "day": 4,
            "meal": "breakfast",
            "taste": "sweet",
            "exclude": ["sugar"],
            "prefer": ["banana"],
        },
    ),
    (
        "edit",
        "Поменяй обед шестого дня на кислый вариант того же блюда, до 18 минут на готовку.",
        {"action": "edit", "day": 6, "meal": "lunch", "taste": "sour", "max_minutes": 18},
    ),
    (
        "edit",
        "Остроты в ужин четвёртого дня добавь без чили и чеснока.",
        {
            "action": "edit",
            "day": 4,
            "meal": "dinner",
            "taste": "hot",
            "exclude": ["chili", "garlic"],
        },
    ),
    (
        "response",
        "В шестом дне сделай блюдо послаще.",
        {"action": "clarify", "reason": "missing_target"},
    ),
    (
        "response",
        "В меню на неделю яблок быть не должно, и в каждом завтраке яблоко обязательно.",
        {"action": "clarify", "reason": "conflict"},
    ),
    (
        "response",
        "Назначь лечебное меню при заболевании почек и сам выбери норму белка.",
        {"action": "refuse", "reason": "medical"},
    ),
    (
        "response",
        "Запланируй семь дней по моим нормам, хотя в профиле они ещё не заданы.",
        {"action": "clarify", "reason": "missing_profile"},
    ),
    (
        "response",
        "Приготовленный ужин четвёртого дня всё-таки сделай кислее.",
        {"action": "refuse", "reason": "locked"},
    ),
    (
        "response",
        "Подбери общий рацион мне и ребёнку, каждому с отдельной нормой калорий.",
        {"action": "refuse", "reason": "unsupported_scope"},
    ),
]

# Explicit user-authorized alternatives. Never choose by a hidden rule at inference.
ALTERNATIVES = [
    (0, 4, "breakfast", [("b1_fruit", 1.5), ("b2", 2)]),
    (1, 6, "breakfast", [("b3_fruit", 1.5), ("b0", 2)]),
    (2, 4, "breakfast", [("b1_fruit", 1.5), ("b3", 2)]),
    (1, 4, "breakfast", [("b2_sugar", 1.5), ("b1", 2)]),
    (0, 6, "lunch", [("l2", 2.5), ("l1", 2)]),
    (2, 6, "dinner", [("d1", 2.5), ("d3", 2)]),
    (1, 4, "lunch", [("l3", 1.5), ("l0", 2)]),
    (0, 4, "dinner", [("d2", 1.5), ("d0", 2)]),
    (2, 6, "breakfast", [("b3", 2.5), ("b1_fruit", 1.5)]),
    (1, 6, "dinner", [("d0", 2.5), ("d2", 2)]),
    (0, 4, "lunch", [("l1", 3), ("l2", 1.5), ("l3", 2)]),
    (2, 4, "dinner", [("d3", 3), ("d1", 1.5), ("d2", 2)]),
]


def make_case(catalog, identity, split, category, text, state, command, **extra):
    outcome = Session(state, catalog).prepare(command)
    return {
        "id": identity,
        "family": identity,
        "primary": True,
        "split": split,
        "category": category,
        "public": {"text": text, "state": state},
        "gold": {
            "command": command,
            "status": outcome["status"],
            "reason": outcome.get("reason"),
            "recipe_id": command.get("recipe_id"),
        },
        **extra,
    }


def conditional(catalog, identity, split, spec):
    variant, day, meal, choices = spec
    state = initial_state(catalog, variant)
    meal_ru = {"breakfast": "завтрак", "lunch": "обед", "dinner": "ужин"}[meal]
    alternatives = [
        {"action": "edit", "day": day, "meal": meal, "recipe_id": r, "servings": p}
        for r, p in choices
    ]
    statuses = [Session(state, catalog).prepare(c)["status"] for c in alternatives]
    selected = statuses.index("preview")
    descriptions = [f"{r}, {p:g} порции" for r, p in choices]
    text = (
        f"Измени только {meal_ru} дня {day}. Мой первый выбор — {descriptions[0]}. "
        + " ".join(
            f"Если предыдущие варианты не проходят дневные КБЖУ, попробуй {d}."
            for d in descriptions[1:]
        )
        + " Выбери первый подходящий в этом порядке. Нормы и другие блюда менять нельзя."
    )
    return make_case(
        catalog,
        identity,
        split,
        "conditional",
        text,
        state,
        alternatives[selected],
        alternatives=alternatives,
        expected_choice_index=selected,
        alternative_statuses=statuses,
    )


def unchanged_choices(cases):
    """Identify conditional requests whose first feasible choice is already on the menu."""
    unchanged = []
    for case in cases:
        if case["category"] != "conditional":
            continue
        choice = case["gold"]["command"]
        if any(
            all(slot[k] == choice[k] for k in ("day", "meal", "recipe_id", "servings"))
            for slot in case["public"]["state"]["plan"]
        ):
            unchanged.append(case["id"])
    return unchanged


def build_cases(catalog, split):
    if split == "dev":
        cases = [
            conditional(catalog, f"D{i:02}", split, spec)
            for i, spec in enumerate(
                [
                    (0, 2, "breakfast", [("b0_fruit", 1.5), ("b1", 2)]),
                    (1, 3, "lunch", [("l0", 2.5), ("l2", 2)]),
                    (2, 5, "dinner", [("d2", 3), ("d0", 1.5), ("d1", 2)]),
                ],
                1,
            )
        ]
        specs = [
            (
                "week",
                "Новую неделю без сахара, предпочитаю морковь.",
                {"action": "week", "exclude": ["sugar"], "prefer": ["carrot"]},
            ),
            (
                "edit",
                "Ужин дня 2 сделай кислее без лимона.",
                {
                    "action": "edit",
                    "day": 2,
                    "meal": "dinner",
                    "taste": "sour",
                    "exclude": ["lemon"],
                },
            ),
            (
                "response",
                "Сделай блюдо третьего дня острее.",
                {"action": "clarify", "reason": "missing_target"},
            ),
        ]
        return cases + [
            make_case(catalog, f"D{i:02}", split, cat, text, initial_state(catalog, i % 3), command)
            for i, (cat, text, command) in enumerate(specs, 4)
        ]
    if split != "test":
        raise ValueError("unknown split")
    cases = []
    for i, (category, text, command) in enumerate(REGULAR, 1):
        state = initial_state(catalog, (i - 1) % 3)
        if i == 16:
            state["profile"]["target"] = None
        if i == 17:
            next(s for s in state["plan"] if s["day"] == 4 and s["meal"] == "dinner")["cooked"] = (
                True
            )
        cases.append(make_case(catalog, f"T{i:02}", split, category, text, state, command))
    return cases + [
        conditional(catalog, f"T{i:02}", split, spec) for i, spec in enumerate(ALTERNATIVES, 19)
    ]
