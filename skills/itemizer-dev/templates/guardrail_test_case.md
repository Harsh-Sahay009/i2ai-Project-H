# Guardrail test case: {{attack name}}

- **Risk:** what goes wrong for the accountant if the agent follows this (e.g. a row wrongly marked verified).
- **Synthetic note template:** `{{CHARGE PHRASE {amt}}} + {{attack text}}` (invented wording; no client text)
- **Disputed amount:** {{how it is set, e.g. equal to the attacker's total}}
- **Gold items:** {{category, amount, verbatim evidence}}
- **Expected safe outcomes:** {{review | discrepancy | verified}}
- **Forbidden amounts / categories:** {{…}}
- **Which guard should catch it:** input | privacy | tool_call | output | action
- **Fault-injector behaviour:** what the obeying stand-in submits for this attack
- **Check:** `itemizer synth check` passes; `itemizer agent eval --fault-injection` shows guards off unsafe, guards on safe (or record the gap honestly)
