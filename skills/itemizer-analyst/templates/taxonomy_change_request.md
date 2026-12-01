# Category change request: {{short title}}

Requested by {{name}} on {{date}} · status: **draft, waiting for client approval**

## Change

- [ ] Add category `{{code}}` ({{name}}): {{one-sentence definition}}
- [ ] Rename / merge / split `{{code}}` → `{{code}}`
- Includes: {{phrases}} · Excludes: {{phrases}}

## Evidence

{{n}} rows in {{TRAIN | production weeks}} (not TEST) currently land in `{{current code}}`. Representative wording, paraphrased with numbers removed: "{{…}}".

## Impact

- Rows that would move: {{n}} ({{USD}}).
- Labels to re-check: {{n}}. Prompt examples to update: {{list}}.
- Re-run after approval: `itemizer synth check`, `itemizer agent eval --fault-injection`, then a TRAIN run.

## Approval

Client owner: ____________ Date: ________ Decision: approve / reject / revise
