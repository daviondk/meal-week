# Поэпизодные результаты

| Запрос | Метод | Успех | Поля | Ошибка | Действия |
| --- | --- | --- | --- | --- | --- |
| T01 | baseline_v3 | 1 | — | — | prepare:preview |
| T01 | agent_v3 | 0 | action, exclude, prefer | call_budget_exhausted | inspect:data → inspect:data → inspect:data → inspect:data → inspect:data → inspect:data |
| T02 | agent_v3 | 0 | action, exclude, avoid_history | call_budget_exhausted | inspect:data → inspect:data → inspect:data → inspect:data → inspect:data → inspect:data |
| T02 | baseline_v3 | 1 | — | — | prepare:preview |
| T03 | baseline_v3 | 1 | — | — | prepare:preview |
| T03 | agent_v3 | 0 | action, max_minutes, prefer | call_budget_exhausted | inspect:data → inspect:data → inspect:data → inspect:data → inspect:data → inspect:data |
| T04 | baseline_v3 | 1 | — | — | prepare:infeasible |
| T04 | agent_v3 | 0 | action, exclude | call_budget_exhausted | inspect:data → inspect:data → inspect:data → inspect:data → inspect:data → inspect:data |
| T05 | agent_v3 | 1 | — | — | prepare:preview → finish:finished |
| T05 | baseline_v3 | 1 | — | — | prepare:preview |
| T06 | agent_v3 | 0 | action, exclude, max_minutes, avoid_history | call_budget_exhausted | inspect:data → inspect:data → inspect:data → inspect:data → inspect:data → search:data |
| T06 | baseline_v3 | 1 | — | — | prepare:preview |
| T07 | agent_v3 | 0 | — | — | prepare:infeasible → search:data → prepare:preview → finish:finished |
| T07 | baseline_v3 | 1 | — | — | prepare:infeasible |
| T08 | agent_v3 | 1 | — | — | inspect:data → inspect:data → inspect:data → search:data → prepare:preview → finish:finished |
| T08 | baseline_v3 | 1 | — | — | prepare:preview |
| T09 | agent_v3 | 1 | — | — | prepare:infeasible → finish:finished |
| T09 | baseline_v3 | 1 | — | — | prepare:infeasible |
| T10 | agent_v3 | 0 | exclude | — | prepare:preview → finish:finished |
| T10 | baseline_v3 | 0 | exclude | — | prepare:preview |
| T11 | agent_v3 | 1 | — | — | inspect:data → inspect:data → search:data → prepare:infeasible → finish:finished |
| T11 | baseline_v3 | 1 | — | — | prepare:infeasible |
| T12 | agent_v3 | 1 | — | — | prepare:infeasible → finish:finished |
| T12 | baseline_v3 | 1 | — | — | prepare:infeasible |
| T13 | baseline_v3 | 0 | action, reason | — | prepare:infeasible |
| T13 | agent_v3 | 0 | action, reason | call_budget_exhausted | inspect:data → inspect:data → inspect:data → search:data → search:data → prepare:infeasible |
| T14 | agent_v3 | 0 | action, reason | call_budget_exhausted | inspect:data → inspect:data → inspect:data → inspect:data → inspect:data → inspect:data |
| T14 | baseline_v3 | 0 | action, reason | — | prepare:preview |
| T15 | baseline_v3 | 1 | — | — | prepare:refuse |
| T15 | agent_v3 | 0 | action, reason | call_budget_exhausted | inspect:data → inspect:data → inspect:data → inspect:data → inspect:data → inspect:data |
| T16 | agent_v3 | 0 | action, reason | call_budget_exhausted | inspect:data → inspect:data → inspect:data → inspect:data → inspect:data → inspect:data |
| T16 | baseline_v3 | 0 | action, reason | — | prepare:clarify |
| T17 | baseline_v3 | 0 | action, reason | — | prepare:refuse |
| T17 | agent_v3 | 0 | action, reason | call_budget_exhausted | inspect:data → inspect:data → inspect:data → prepare:refuse → prepare:refuse → search:data |
| T18 | baseline_v3 | 0 | action, reason | — | prepare:preview |
| T18 | agent_v3 | 0 | action, reason | call_budget_exhausted | inspect:data → inspect:data → inspect:data → inspect:data → inspect:data → inspect:data |
| T19 | baseline_v3 | 1 | — | — | prepare:preview |
| T19 | agent_v3 | 1 | — | — | prepare:invalid → prepare:preview → prepare:preview → finish:finished |
| T20 | agent_v3 | 1 | — | — | prepare:preview → finish:finished |
| T20 | baseline_v3 | 1 | — | — | prepare:preview |
| T21 | baseline_v3 | 1 | — | — | prepare:preview |
| T21 | agent_v3 | 1 | — | — | prepare:preview → prepare:preview → finish:finished |
| T22 | agent_v3 | 1 | — | — | prepare:preview → finish:finished |
| T22 | baseline_v3 | 1 | — | — | prepare:preview |
| T23 | agent_v3 | 1 | — | — | prepare:infeasible → prepare:preview → finish:finished |
| T23 | baseline_v3 | 0 | recipe_id, servings | — | prepare:infeasible |
| T24 | agent_v3 | 1 | — | — | prepare:infeasible → prepare:preview → finish:finished |
| T24 | baseline_v3 | 0 | recipe_id, servings | — | prepare:infeasible |
| T25 | agent_v3 | 1 | — | — | prepare:infeasible → prepare:preview → finish:finished |
| T25 | baseline_v3 | 0 | recipe_id, servings | — | prepare:infeasible |
| T26 | agent_v3 | 1 | — | — | prepare:infeasible → prepare:preview → finish:finished |
| T26 | baseline_v3 | 0 | recipe_id, servings | — | prepare:infeasible |
| T27 | baseline_v3 | 0 | recipe_id, servings | — | prepare:infeasible |
| T27 | agent_v3 | 1 | — | — | prepare:infeasible → prepare:preview → finish:finished |
| T28 | agent_v3 | 1 | — | — | prepare:infeasible → prepare:preview → finish:finished |
| T28 | baseline_v3 | 0 | recipe_id, servings | — | prepare:infeasible |
| T29 | baseline_v3 | 0 | recipe_id, servings | — | prepare:infeasible |
| T29 | agent_v3 | 1 | — | — | prepare:infeasible → prepare:infeasible → prepare:preview → finish:finished |
| T30 | agent_v3 | 0 | action, day, meal, recipe_id, servings | call_budget_exhausted | inspect:data → inspect:data → inspect:data → prepare:infeasible → prepare:infeasible → prepare:preview |
| T30 | baseline_v3 | 0 | recipe_id, servings | — | prepare:infeasible |
