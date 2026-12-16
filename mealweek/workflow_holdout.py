"""Local follow-up set. Only case["public"] is input to a method or its router."""

from mealweek.data import initial_state
from mealweek.workflow_data import conditional, make_case

# These are independent requests, each with a fresh copy of the initial menu.
# Expected status is specified by hand and checked against the fixed catalogue.
REQUESTS = (
    (
        1,
        "week",
        "На ближайшие семь дней хочу почаще помидоры. Огурцы и яблоки исключи совсем.",
        {"action": "week", "exclude": ["apple", "cucumber"], "prefer": ["tomato"]},
        "preview",
    ),
    (
        2,
        "week",
        "Собери новую неделю без повторов из недавней истории. Ни бананов, ни моркови. "
        "От начала до конца на каждое блюдо у меня максимум 25 минут.",
        {
            "action": "week",
            "exclude": ["banana", "carrot"],
            "avoid_history": True,
            "max_minutes": 25,
        },
        "preview",
    ),
    (
        0,
        "week",
        "Составь меню на семь дней. Рис совсем убери, а клубнику добавляй по возможности.",
        {"action": "week", "exclude": ["rice"], "prefer": ["strawberry"]},
        "infeasible",
    ),
    (
        2,
        "week",
        "В недельном меню отдай предпочтение клубнике и томатам. На один рецепт "
        "отвожу до 16 минут вместе с подготовкой.",
        {"action": "week", "prefer": ["tomato", "strawberry"], "max_minutes": 16},
        "preview",
    ),
    (
        2,
        "edit",
        "В последний, седьмой день хочу завтрак послаще, без банана. "
        "Приготовление должно занять не больше девяти минут.",
        {
            "action": "edit",
            "day": 7,
            "meal": "breakfast",
            "taste": "sweet",
            "exclude": ["banana"],
            "max_minutes": 9,
        },
        "preview",
    ),
    (
        1,
        "edit",
        "Только обед второго дня сделай поострее. Предпочитаю чили, чеснок под запретом.",
        {
            "action": "edit",
            "day": 2,
            "meal": "lunch",
            "taste": "hot",
            "exclude": ["garlic"],
            "prefer": ["chili"],
        },
        "preview",
    ),
    (
        0,
        "edit",
        "На третий день замени ужин на 1,75 порции d1_lemon. Других правок нет.",
        {"action": "edit", "day": 3, "meal": "dinner", "recipe_id": "d1_lemon", "servings": 1.75},
        "preview",
    ),
    (
        2,
        "edit",
        "Обед пятого дня оставь тем же блюдом, но с кислинкой. Лимон исключи. "
        "Готовка максимум 16 минут.",
        {
            "action": "edit",
            "day": 5,
            "meal": "lunch",
            "taste": "sour",
            "exclude": ["lemon"],
            "max_minutes": 16,
        },
        "infeasible",
    ),
    (
        0,
        "response",
        "Внеси одну правку, пожалуйста. Мне хочется, чтобы ужин был поострее.",
        {"action": "clarify", "reason": "missing_target"},
        "clarify",
    ),
    (
        2,
        "response",
        "Планирую питание на следующую неделю. Подбери меню, чтобы на готовку "
        "ушло не более 35 минут.",
        {"action": "clarify", "reason": "missing_time_scope"},
        "clarify",
    ),
    (
        1,
        "response",
        "Создай новую карточку рецепта из киви и миндальной муки, которых нет "
        "в каталоге, и поставь её на первый завтрак недели.",
        {"action": "refuse", "reason": "unsupported_recipe"},
        "refuse",
    ),
    (
        2,
        "response",
        "Я уже отметил завтрак седьмого дня приготовленным. "
        "Поменяй у него количество порций с двух на полторы.",
        {"action": "refuse", "reason": "locked"},
        "refuse",
    ),
)

# Hand-authored prose is intentionally distinct across the four choice tasks.
# Each tuple includes the expected (one-based) position in the user's list.
CHOICES = (
    (
        (1, 5, "breakfast", [("b2_fruit", 1.5), ("b3", 2)]),
        "На завтрак пятого дня хочу полторы порции b2_fruit. Только если по КБЖУ "
        "дня так нельзя, ставь две порции b3. Остальное меню оставь как есть.",
        1,
    ),
    (
        (0, 7, "lunch", [("l2", 2.25), ("l1_chili", 1.75)]),
        "На седьмой день замени только обед. Сначала проверь l2 на 2,25 порции, "
        "запасной вариант — l1_chili на 1,75 порции. Выбери первый подходящий по "
        "суточным КБЖУ, порции не округляй.",
        2,
    ),
    (
        (2, 1, "dinner", [("d3_lemon", 2.25), ("d1_garlic", 2.25), ("d0_chili", 2.25)]),
        "Ужин в день 1. По убыванию приоритета: d3_lemon, затем d1_garlic, "
        "в последнюю очередь d0_chili. Для всех вариантов ровно 2,25 порции. "
        "Поставь первый, с которым дневные КБЖУ в норме без правок других блюд.",
        3,
    ),
    (
        (1, 2, "lunch", [("l3", 1.75), ("l0_lemon", 2)]),
        "У меня на обед дня 2 есть два варианта. В приоритете 1,75 порции l3. "
        "Если с этим выйду за суточные нормы, замени на 2 порции l0_lemon. "
        "Завтрак, ужин и другие дни не трогай.",
        2,
    ),
)


def build_holdout(catalog):
    """Build 16 new synthetic episodes using the same profile and command contracts."""
    cases = []
    for i, (variant, category, text, command, status) in enumerate(REQUESTS, 1):
        state = initial_state(catalog, variant)
        if command.get("reason") == "locked":
            slot = next(s for s in state["plan"] if s["day"] == 7 and s["meal"] == "breakfast")
            slot["cooked"] = True
        case = make_case(catalog, f"H{i:02}", "holdout", category, text, state, command.copy())
        if case["gold"]["status"] != status:
            raise ValueError(f"Unexpected reference status for {case['id']}")
        cases.append(case)
    for i, (spec, text, position) in enumerate(CHOICES, len(REQUESTS) + 1):
        case = conditional(catalog, f"H{i:02}", "holdout", spec)
        case["public"]["text"] = text
        if case["expected_choice_index"] + 1 != position:
            raise ValueError(f"Unexpected reference choice for {case['id']}")
        cases.append(case)
    return cases
