## 1. Registry

- [x] 1.1 Implement Tool Registry with schema generation from type hints (`itemizer.agent.tools`)
- [x] 1.2 Implement docstring linter and doctest runner; add `itemizer tools lint` to CI (as `itemizer agent tools --lint` and a test; the repo has no CI service yet)

## 2. Pipeline tools

- [x] 2.1 Implement `extract_money_spans` and `lookup_abbreviation`
- [x] 2.2 Implement `get_charge_categories`
- [x] 2.3 Implement `compute_rate_times_quantity` and `verify_evidence_span` with span validation
- [x] 2.4 Implement `reconcile_row`
- [x] 2.5 Implement `submit_itemization` and `escalate_to_review`
- [x] 2.6 Write docstrings to the standard with runnable examples on SYNTH notes (one invented note, `EXAMPLE_NOTE`)

## 3. MCP

- [ ] 3.1 Implement MCP stdio server and `.mcp.json` for Claude Code
- [ ] 3.2 Implement the five analyst tools with restrictions and caps
- [ ] 3.3 Implement MCP call logging

## 4. Tests

- [ ] 4.1 Tests per scenario in `agent-tools` and `mcp-analyst-tools` (`agent-tools` done in `tests/test_agent.py`; MCP not built)
