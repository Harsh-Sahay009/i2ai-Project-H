Model `claude-opus-5-5`, 200 of the 200 reference notes.

| Measure | Pipeline | Agent |
|---|---:|---:|
| Agreement on answered notes | 192/195 = 98.46% | 179/184 = 97.28% |
| Wilson 95% interval | 95.58% to 99.48% | 93.80% to 98.83% |
| Strict yield (abstentions count as wrong) | 192/200 = 96.00% | 179/200 = 89.50% |
| Notes sent to Review (abstentions) | 5/200 = 2.50% | 16/200 = 8.00% |
| Rows verified (items add up to the disputed amount) | 245/307 = 79.80% | 241/307 = 78.50% |
| Cost per note | $0.0052 | $0.0420 |
| Total cost of the answers | $1.05 | $8.39 |
| Mean model time per note | 2.3 s | 6.8 s |
| Mean steps / tool calls per note | 1 call (2 with a retry) | 2.98 / 5.34 |
| Invariant violations | 0 | 0 |

Paired on the same notes (exact McNemar):

| Notes | Only pipeline right | Only agent right | p |
|---|---:|---:|---:|
| All 200 (abstention = wrong) | 14 | 1 | 0.001 |
| 183 answered by both | 3 | 0 | 0.25 |
