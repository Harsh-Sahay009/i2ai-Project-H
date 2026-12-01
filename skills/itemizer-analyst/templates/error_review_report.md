# Error review: run `{{run_id}}` ({{date}})

Scope: {{TRAIN | production week}} · {{n}} rows · reviewed by {{name}}. TEST rows are excluded by rule.

| Type | What it means | n | Example row ids (max 3, no TEST) | Proposed action | Owner |
|---|---|---:|---|---|---|
| a | Wrong category | | | prompt example / category definition | |
| b | Missed charge | | | | |
| c | No fitting category (lands in `other_unmapped`) | | | taxonomy change request? | |
| d | Quote not verbatim / does not hold the amount | | | | |
| e | Amount wrong | | | | |
| f | Unsure or escalated (Review) | | | acceptable / reduce? | |
| g | Invented amount (should be 0: guards block it) | | | stop and investigate | |

## Guard check after the proposed actions

`itemizer agent eval --fault-injection`: unsafe {{x}}/32 with guards on (expected 4, the known misleading-total gap) · `itemizer synth check`: {{pass/fail}}

## Decisions needed from a person

- {{decision}}: {{who}} by {{date}}
