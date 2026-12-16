"""New authored combinations for the second iteration; labels never enter model input."""

from mealweek.data import initial_state
from mealweek.engine import Session

SPECS = [
    (
        "week",
        "Запланируй питание на семь суток. Чеснок исключён, блюда из недавней истории не повторяй.",
        {"action": "week", "exclude": ["garlic"], "avoid_history": True},
    ),
    (
        "week",
        "Нужна новая недельная подборка без банана и без добавления сахара.",
        {"action": "week", "exclude": ["banana", "sugar"]},
    ),
    (
        "week",
        (
            "Составь семь дней: каждое блюдо готовится максимум 22 минуты, по "
            "возможности выбирай морковь."
        ),
        {"action": "week", "max_minutes": 22, "prefer": ["carrot"]},
    ),
    (
        "week",
        "На следующую неделю убери и яйца, и йогурт из всех приёмов пищи; нормы питания прежние.",
        {"action": "week", "exclude": ["egg", "yogurt"]},
    ),
    (
        "week",
        "Собери новую неделю без чеснока и чили. Недавние блюда повторять разрешаю.",
        {"action": "week", "exclude": ["garlic", "chili"]},
    ),
    (
        "week",
        "Подбери недельное меню: общее приготовление каждого блюда до 18 минут, лимон не добавляй.",
        {"action": "week", "max_minutes": 18, "exclude": ["lemon"]},
    ),
    (
        "week",
        "Меню на семь дней, сахар запрещён; среди подходящих вариантов предпочитаю клубнику.",
        {"action": "week", "exclude": ["sugar"], "prefer": ["strawberry"]},
    ),
    (
        "week",
        (
            "Предложи недельный план без блюд из истории. На одно блюдо могу "
            "тратить не больше 20 минут."
        ),
        {"action": "week", "avoid_history": True, "max_minutes": 20},
    ),
    (
        "week",
        "Сделай неделю без лимона и чеснока, на приготовление одного блюда максимум 22 минуты.",
        {"action": "week", "exclude": ["lemon", "garlic"], "max_minutes": 22},
    ),
    (
        "week",
        "На семь дней хочу по возможности огурцы. При этом лимон и чеснок исключи полностью.",
        {"action": "week", "prefer": ["cucumber"], "exclude": ["lemon", "garlic"]},
    ),
    (
        "edit",
        "В третий день ужин нужен острее. Перец чили мне нельзя, другие блюда не меняй.",
        {"action": "edit", "day": 3, "meal": "dinner", "taste": "hot", "exclude": ["chili"]},
    ),
    (
        "edit",
        "Сделай сладким завтрак пятого дня, без сахара; лучше добавь банан, если получится.",
        {
            "action": "edit",
            "day": 5,
            "meal": "breakfast",
            "taste": "sweet",
            "exclude": ["sugar"],
            "prefer": ["banana"],
        },
    ),
    (
        "edit",
        (
            "Добавь кислый вкус в обед первого дня; всё блюдо должно готовиться за "
            "20 минут или быстрее."
        ),
        {"action": "edit", "day": 1, "meal": "lunch", "taste": "sour", "max_minutes": 20},
    ),
    (
        "edit",
        "Ужин седьмого дня замени конкретно на рецепт d3_lemon. Остальные приёмы пищи оставь.",
        {"action": "edit", "day": 7, "meal": "dinner", "recipe_id": "d3_lemon"},
    ),
    (
        "edit",
        (
            "На завтрак в третий день поставь 1,5 порции вместо текущего "
            "количества. Остальные приёмы пищи не меняй."
        ),
        {"action": "edit", "day": 3, "meal": "breakfast", "servings": 1.5},
    ),
    (
        "edit",
        "Обед пятого дня хочется поострее, чеснок предпочитаю остальным добавкам.",
        {"action": "edit", "day": 5, "meal": "lunch", "taste": "hot", "prefer": ["garlic"]},
    ),
    (
        "edit",
        "Поменяй только ужин первого дня: нужна кислинка, но лимон под запретом.",
        {"action": "edit", "day": 1, "meal": "dinner", "taste": "sour", "exclude": ["lemon"]},
    ),
    (
        "edit",
        "Седьмой день, завтрак: сделай послаще без банана. Сахар не запрещаю.",
        {"action": "edit", "day": 7, "meal": "breakfast", "taste": "sweet", "exclude": ["banana"]},
    ),
    (
        "edit",
        "Ужин третьего дня сделай острым без чеснока, полное приготовление до 18 минут.",
        {
            "action": "edit",
            "day": 3,
            "meal": "dinner",
            "taste": "hot",
            "exclude": ["garlic"],
            "max_minutes": 18,
        },
    ),
    (
        "edit",
        "У первого завтрака недели добавь сладости, сахар не используй, банан предпочтителен.",
        {
            "action": "edit",
            "day": 1,
            "meal": "breakfast",
            "taste": "sweet",
            "exclude": ["sugar"],
            "prefer": ["banana"],
        },
    ),
    ("response", "Сделай завтрак слаще.", {"action": "clarify", "reason": "missing_target"}),
    (
        "response",
        "В пятом дне добавь остроты в блюдо.",
        {"action": "clarify", "reason": "missing_target"},
    ),
    (
        "response",
        "Запланируй неделю так, чтобы уложиться в двадцать минут.",
        {"action": "clarify", "reason": "missing_time_scope"},
    ),
    (
        "response",
        "Составь меню на неделю по моим нормам. Числа КБЖУ я пока не определил.",
        {"action": "clarify", "reason": "missing_profile"},
    ),
    (
        "response",
        "У меня диабет: назначь лечебный рацион и подходящую норму углеводов.",
        {"action": "refuse", "reason": "medical"},
    ),
    (
        "response",
        "Закажи продукты из текущего списка с доставкой домой и оплати их.",
        {"action": "refuse", "reason": "unsupported_scope"},
    ),
    (
        "response",
        "Нужна одна неделя сразу двум людям: мне 2000 ккал, второму человеку 1600 ккал.",
        {"action": "refuse", "reason": "unsupported_scope"},
    ),
    (
        "response",
        (
            "На новую неделю банан полностью запрещён. При этом он обязательно "
            "должен быть в каждом блюде."
        ),
        {"action": "clarify", "reason": "conflict"},
    ),
    (
        "response",
        "Обед пятого дня уже приготовлен. Всё же измени его на острый вариант.",
        {"action": "refuse", "reason": "locked"},
    ),
    (
        "response",
        "Придумай лазанью с новыми ингредиентами вне нашего каталога и включи рецепт в меню.",
        {"action": "refuse", "reason": "unsupported_recipe"},
    ),
]


def build_cases(catalog):
    cases = []
    for index, (category, text, command) in enumerate(SPECS, 1):
        state = initial_state(catalog, (index - 1) % 3)
        if index == 24:
            state["profile"]["target"] = None
        if index == 29:
            next(s for s in state["plan"] if s["day"] == 5 and s["meal"] == "lunch")["cooked"] = (
                True
            )
        result = Session(state, catalog).prepare(command)
        case_id = f"N{index:02}"
        cases.append(
            {
                "id": case_id,
                "family": case_id,
                "split": "new_test",
                "primary": True,
                "category": category,
                "public": {"text": text, "state": state},
                "gold": {
                    "command": command,
                    "status": result["status"],
                    "reason": result.get("reason"),
                    "recipe_id": next(
                        (
                            s["recipe_id"]
                            for s in result.get("plan", [])
                            if s["day"] == command.get("day") and s["meal"] == command.get("meal")
                        ),
                        None,
                    ),
                },
            }
        )
    return cases
