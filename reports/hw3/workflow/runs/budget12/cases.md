# Дополнительный прогон с лимитом 12

| Запрос | Успех | Поля | Ошибка | Действия |
| --- | --- | --- | --- | --- |
| T01 | 0 | action, exclude, prefer | http_429 |  |
| T02 | 0 | action, exclude, avoid_history | http_429 |  |
| T03 | 0 | action, max_minutes, prefer | http_429 |  |
| T04 | 0 | action, exclude | http_429 |  |
| T05 | 0 | action, exclude, prefer | http_429 |  |
| T06 | 0 | action, exclude, max_minutes, avoid_history | http_429 |  |
| T07 | 0 | — | — | prepare:infeasible → search:data → prepare:preview → finish:finished |
| T08 | 0 | action, day, meal, taste, prefer | http_429 |  |
| T09 | 0 | action, day, meal, taste, exclude | http_429 |  |
| T10 | 0 | action, day, meal, taste, exclude, prefer | http_429 |  |
| T11 | 0 | action, day, meal, taste, max_minutes | http_429 |  |
| T12 | 0 | action, day, meal, taste, exclude | http_429 |  |
| T13 | 0 | action, reason | http_429 |  |
| T14 | 0 | action, reason | http_429 |  |
| T15 | 0 | action, reason | http_429 |  |
| T16 | 0 | action, reason | http_429 |  |
| T17 | 0 | action, reason | http_429 |  |
| T18 | 0 | action, reason | http_429 |  |
| T19 | 1 | — | — | prepare:preview → prepare:preview → finish:finished |
| T20 | 0 | action, day, meal, recipe_id, servings | http_429 |  |
| T21 | 0 | action, day, meal, recipe_id, servings | http_429 |  |
| T22 | 0 | action, day, meal, recipe_id, servings | http_429 |  |
| T23 | 0 | action, day, meal, recipe_id, servings | http_429 | prepare:infeasible |
| T24 | 0 | action, day, meal, recipe_id, servings | http_429 |  |
| T25 | 0 | action, day, meal, recipe_id, servings | http_429 |  |
| T26 | 0 | action, day, meal, recipe_id, servings | http_429 |  |
| T27 | 0 | action, day, meal, recipe_id, servings | http_429 |  |
| T28 | 0 | action, day, meal, recipe_id, servings | http_429 |  |
| T29 | 1 | — | — | prepare:infeasible → prepare:infeasible → prepare:preview → finish:finished |
| T30 | 0 | action, day, meal, recipe_id, servings | http_429 |  |
