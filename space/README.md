---
title: Freight Invoice Itemizer Agent
emoji: 🧾
colorFrom: indigo
colorTo: gray
sdk: gradio
sdk_version: 6.32.0
python_version: "3.12"
app_file: app.py
pinned: false
short_description: A tool-calling agent itemizes freight dispute notes, with guardrails
---

# Freight Invoice Itemizer: agent demo

A tool-calling agent turns a carrier's free-text dispute note into charge items, each with a category, an amount and the exact words it came from, and reconciles them against the disputed amount without editing an amount. The page runs the agent with guardrails **off and on** side by side and shows every tool call and guard decision.

* **Replay** (default) uses recorded Claude Haiku 5.5 turns on 40 synthetic notes. It needs no key and costs nothing.
* **Rules planner** runs any pasted note through the same tools, with a fixed plan instead of an LLM.
* **Failing model** is a fault-injection stand-in that obeys each attack, to show what the guards catch.
* **Live** works only if the Space owner sets an `ANTHROPIC_API_KEY` secret. It is capped per session (`ITEMIZER_LIVE_RUNS_PER_SESSION`, default 6) and in total (`ITEMIZER_LIVE_USD_TOTAL`, default 2.00).

All notes are synthetic: there is no client data in this Space. Built with Claude Code (vibe coding with review) by Team 22, 95-891 Introduction to AI, Carnegie Mellon University. Source, tests and the full evaluation: https://github.com/Harsh-Sahay009/i2ai-Project-H
