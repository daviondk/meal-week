"""Compare a reviewed Russian ingredient basket in pinned public reference sources."""

import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from urllib.request import urlopen
from zipfile import ZipFile

from mealweek_eda import NUTRIENTS, get_usda_archive, rows

ROOT = Path(__file__).resolve().parents[1]
ION_URL = (
    "https://ion.ru/nauka/baza-dannykh-khimicheskogo-sostava/"
    "1-1-baza-dannykh/1.1_baza%20dannih.html"
)
ION_SHA256 = "155107ddb381c14721c77fe995d604a5197982441446b54034e4d84645efbd6d"
ION_CACHE = ROOT / "data/ion/page.html"
MAPPING = ROOT / "datasets/nutrition/mapping.json"
OUTPUT = ROOT / "reports/eda"
FIELDS = ("kcal", "protein", "fat", "carbs")
LABELS = {
    "compatible": "подходит по описанию",
    "approximate": "только аналог",
    "not_found": "не найден",
}


def load_ion():
    if not ION_CACHE.exists():
        with urlopen(ION_URL, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != ION_SHA256:
            raise ValueError("The ION page changed; review a new snapshot before updating its hash")
        ION_CACHE.parent.mkdir(parents=True, exist_ok=True)
        ION_CACHE.write_bytes(data)
    data = ION_CACHE.read_bytes()
    if hashlib.sha256(data).hexdigest() != ION_SHA256:
        raise ValueError("The cached ION page does not match the reviewed snapshot")
    # Parse a public JSON literal; never execute the upstream JavaScript.
    literal = data.decode("utf-8").split("const DB = ", 1)[1]
    records, _ = json.JSONDecoder().raw_decode(literal)
    grouped = defaultdict(list)
    for record in records:
        grouped[record["code"]].append(record)
    return grouped


def values_ok(values):
    return all(isinstance(v, (int, float)) and math.isfinite(v) and v >= 0 for v in values.values())


def energy_suspect(values):
    """Loose anomaly screen, not an alternative nutrition calculation."""
    if not values_ok(values):
        return True
    estimate = 4 * values["protein"] + 9 * values["fat"] + 4 * values["carbs"]
    return estimate > 20 and not 0.5 * estimate <= values["kcal"] <= 1.5 * estimate


def fmt(values):
    if values is None:
        return "—"
    return " / ".join(f"{values[f]:.2f}" for f in FIELDS)


def main():
    mapping = json.loads(MAPPING.read_text(encoding="utf-8"))
    ion = load_ion()
    us_names, us_values = {}, defaultdict(dict)
    with ZipFile(get_usda_archive()) as archive:
        us_names = {int(r["fdc_id"]): r["description"] for r in rows(archive, "food")}
        for r in rows(archive, "food_nutrient"):
            if r["nutrient_id"] in NUTRIENTS and r["amount"]:
                us_values[int(r["fdc_id"])][NUTRIENTS[r["nutrient_id"]][0]] = float(r["amount"])
    results = []
    for item in mapping["items"]:
        if len(ion[item["ion"]]) != 1:
            raise ValueError(f"Ambiguous ION code: {item['ion']}")
        ru = ion[item["ion"]][0]
        rv = dict(zip(FIELDS, (ru[k] for k in ("kcal", "prot", "fat", "carbh")), strict=True))
        uv = us_values[item["fdc"]] if item["fdc"] is not None else None
        if uv is not None and (set(uv) != set(FIELDS) or not values_ok(uv)):
            raise ValueError(f"Incomplete FNDDS nutrition: {item['fdc']}")
        flagged = energy_suspect(rv)
        comparable = (
            item["ion_status"] == item["fdc_status"] == "compatible"
            and not flagged
            and uv is not None
        )
        delta = {f: round(uv[f] - rv[f], 4) for f in FIELDS} if uv is not None else None
        results.append(
            {
                **item,
                "ion_name": ru["prod"],
                "ion_values": rv,
                "fdc_name": us_names.get(item["fdc"]),
                "fdc_values": uv,
                "ion_energy_suspect": flagged,
                "comparable": comparable,
                "delta_fndds_minus_ion": delta,
            }
        )
    comparable = [r for r in results if r["comparable"]]
    summary = {
        "date": mapping["date"],
        "basket_size": len(results),
        "ion_url": ION_URL,
        "ion_sha256": ION_SHA256,
        "mapping_sha256": hashlib.sha256(MAPPING.read_bytes()).hexdigest(),
        "ion_statuses": dict(Counter(r["ion_status"] for r in results)),
        "fdc_statuses": dict(Counter(r["fdc_status"] for r in results)),
        "ion_energy_flags": [r["id"] for r in results if r["ion_energy_suspect"]],
        "comparable_pairs": len(comparable),
        "median_absolute_difference_per_100g": {
            f: median(abs(r["delta_fndds_minus_ion"][f]) for r in comparable) for f in FIELDS
        },
        "carbohydrate_warning": (
            "Raw source fields: definitions are not harmonized; "
            "difference is not measurement error."
        ),
        "results": results,
    }
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "nutrition_coverage.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    flat = []
    for r in results:
        entry = {
            k: r[k]
            for k in (
                "id",
                "target",
                "ion",
                "ion_name",
                "ion_status",
                "fdc",
                "fdc_name",
                "fdc_status",
                "ion_energy_suspect",
                "comparable",
                "note",
            )
        }
        for side in ("ion", "fdc"):
            entry.update({f"{side}_{f}": (r[f"{side}_values"] or {}).get(f) for f in FIELDS})
        flat.append(entry)
    with (OUTPUT / "nutrition_coverage.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(flat[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(flat)
    lines = [
        "# Проверка 25 ингредиентов для российского каталога",
        "",
        "Снимок ФИЦ питания от 6 декабря 2026 года и FNDDS 2021–2023. "
        "Это целевая корзина для проверки покрытия, не случайная выборка российского рынка.",
        "",
        "Проверяем крупы и молочные продукты, в том числе пять названий из ревью, "
        "ингредиенты завтраков и салатов, овощи, яйцо и курицу. "
        "Исходные названия, ID и решения сопоставления сохранены в "
        "[таблице](nutrition_coverage.csv) и [разметке](../../datasets/nutrition/mapping.json).",
        "",
        "## Как сопоставляли",
        "",
        "Просматривали названия на русском и английском, состояние продукта, жирность и "
        "доступные компоненты. Не заменяли сырой продукт готовым, ряженку кефиром, лимон соком. "
        "«Подходит по описанию» не означает одинаковые состав, сорт или бренд. "
        "«Не найден» относится к проверенному выпуску FNDDS, а не ко всем данным USDA.",
        "",
        "Дополнительно проверили полноту неотрицательных КБЖУ и грубую согласованность "
        "энергии с 4Б + 9Ж + 4У. При расчётном значении выше 20 ккал отклонение "
        "за пределы 0,5–1,5 от него помечается для ручного разбора. Это диагностический "
        "фильтр; он не доказывает правильность остальных строк и не заменяет энергию источника.",
        "",
        "## Покрытие",
        "",
        "| Источник | Подходит по описанию | Только аналог | Не найден |",
        "| --- | ---: | ---: | ---: |",
    ]
    for label, key in (("ФИЦ питания", "ion"), ("FNDDS", "fdc")):
        counts = summary[f"{key}_statuses"]
        lines.append(
            f"| {label} | {counts.get('compatible', 0)}/25 | "
            f"{counts.get('approximate', 0)}/25 | {counts.get('not_found', 0)}/25 |"
        )
    lines += ["", "| Ингредиент | ФИЦ | FNDDS | Пояснение |", "| --- | --- | --- | --- |"]
    for r in results:
        flag = "; энергия подозрительна" if r["ion_energy_suspect"] else ""
        lines.append(
            f"| {r['target']} | {LABELS[r['ion_status']]}{flag} | "
            f"{LABELS[r['fdc_status']]} | {r['note']} |"
        )
    lines += [
        "",
        "## Расхождения КБЖУ",
        "",
        "Все значения — на 100 г съедобной части; порядок: ккал / белки / жиры / углеводы (г). "
        "В таблице показаны все найденные пары, включая аналоги и подозрительные строки. "
        "В сводные различия входят только пары с совместимым описанием без флага энергии.",
        "",
        "| Ингредиент | ФИЦ, К/Б/Ж/У | FNDDS, К/Б/Ж/У | В сводке |",
        "| --- | --- | --- | --- |",
    ]
    for r in results:
        lines.append(
            f"| {r['target']} | {fmt(r['ion_values'])} | {fmt(r['fdc_values'])} | "
            f"{'да' if r['comparable'] else 'нет'} |"
        )
    lines += [
        "",
        f"Сопоставимых пар после фильтра: **{len(comparable)}**. "
        "Медианы абсолютного расхождения: "
        + fmt(summary["median_absolute_difference_per_100g"])
        + " в порядке К/Б/Ж/У.",
        "",
        "Углеводы приведены как записаны в источниках. FNDDS использует "
        "Carbohydrate, by difference; на странице ФИЦ есть отдельное поле пищевых волокон, "
        "но нет достаточного описания метода для гарантированного преобразования. "
        "Поэтому разность углеводов не трактуется как ошибка одной из баз. "
        "Для общего расчёта сначала нужно согласовать определения; автоматически складывать "
        "поля разных баз нельзя.",
        "",
        "## Решение для MealWeek",
        "",
        "ФИЦ лучше покрывает названия и жирность российских молочных продуктов в этой корзине. "
        "Однако обе найденные строки готовых каш имеют подозрительную энергию; у чеснока "
        "сильное межисточниковое расхождение. Их отправляем на ручную проверку, не исправляем "
        "числа догадкой и не используем в пилоте до подтверждения. "
        "Для сырой грудки подходящее соответствие не подтверждено ни в одной базе.",
        "",
        "Основной источник для расчёта — внутренние проверенные карточки ингредиентов: "
        "для российских молочных продуктов сначала рассматриваем ФИЦ "
        "и этикетку конкретного товара; "
        "FNDDS остаётся дополнительным источником при совпадении состояния и состава. "
        "Ни одну базу целиком основным справочником не объявляем. В карточке сохраняем "
        "источник, ID, дату, жирность, сырой/готовый вес, определения нутриентов "
        "и решение редактора. Изменение данных создаёт новую версию. "
        "Эти 25 строк не являются готовым каталогом рецептов.",
        "",
        "## Воспроизведение и источники",
        "",
        "`uv run --locked --group eda python scripts/nutrition_coverage.py`",
        "",
        f"Публичная [база ФИЦ]({ION_URL}) содержит JSON-массив, используемый её интерфейсом; "
        "скрипт читает этот массив без исполнения JavaScript. Страница загружается в "
        "игнорируемую папку `data/ion/`, проверяется SHA-256. "
        "Для FNDDS используется тот же закреплённый архив, что и в [основном EDA](README.md). "
        "Сырые базы в репозиторий не добавляются. При смене страницы ФИЦ скрипт останавливается: "
        "новую редакцию нужно проверить отдельно. Доступность страницы не заменяет проверку "
        "условий использования для массового импорта в продукт.",
        "",
    ]
    (OUTPUT / "russian_ingredients.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "results"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
