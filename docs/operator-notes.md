# Operator notes

Notes for the people who run and maintain the itemizer on real data. They moved here from the README on 30 November 2026, when the README became the project report.

## Status history

**Current-data closeout (9 November 2026).** The prototype, the separate OpenAI evaluation, the shipment-level export and the assisted review are complete for the supplied export. On GPT-5.4 Mini (the batch pipeline's model in that experiment), the 200-note benchmark has 95.94% answered-note agreement and 94.5% strict yield against the existing reference. The current pipeline-and-agent results on Claude Opus 5.5 are in [`deliverables/algorithm_comparison/`](../deliverables/algorithm_comparison/README.md). That is not independently double-labelled accuracy on all data. Review exclusions and the outstanding human, client and new-export acceptance requirements are stated explicitly. Start with the [final methodology report](../deliverables/final_methodology_report.md) and the [rerun guide](../deliverables/final_rerun_guide.md). Historical prototype results remain in `openspec/changes/add-d3-thin-path/live-check.md`. The eight-page [final report PDF](../output/pdf/Freight_Analytics_Final_Report.pdf) has aggregate results and limitations; confidential review workbooks and source data remain private.

**15 November update.** The [TP2 review addendum](../deliverables/archive/tp2_harsh_review_2026-11-15.md) records the client contact's Phase 3 approval, newer amount-field and USD guidance, verification of hazmat and GST handling, and assisted review of the actual 200-note reference. It supersedes older assumptions. Human and client label acceptance remain open.

## Local readiness and restoring shared labels

The `codex/integrate-latest` branch combined `main` with the readiness fixes. `itemizer doctor` validates local setup without model calls or file changes; exit 0 means the setup is ready, not that D3 is accepted. New splits pin every prompt example to TRAIN. Existing locked splits are not changed.

Keep each local checkout outside iCloud-managed Desktop storage, and do not mix generated experiment records between checkouts.

The shared `test_provisional.json` holds model-drafted labels, not human-reviewed ground truth. Keep it separate from a newly reconstructed split, because the two experiments have different TEST membership. Restoring the original experiment also needs its split manifest, provisional record, labelling and agreement records, and run and KPI artifacts. Do not create approval or freeze records merely to make the application run.

The local `data/incoming/<name>/` folder keeps the received file and any portable review materials. A portable review workbook can support reading and corrections, but must not be imported into the reconstructed experiment. Keep the original label file, and import a reviewed workbook only against its matching original TEST set with the supported review command.

## macOS editable-install repair

On macOS with Python 3.14, an editable package may fail to import if its `.pth` file carries the hidden filesystem flag. Check with `ls -lO .venv/lib/python*/site-packages/*itemizer*.pth`. A local non-hidden `.pth` holding the absolute project `src` path restores discovery. This repairs the environment and does not change extraction behaviour. Recheck with `uv run python -c "import itemizer"`.

If your shell exports a `PYTHONPATH` or `VIRTUAL_ENV` for another project, run the tests with `env -u PYTHONPATH -u VIRTUAL_ENV uv run --group dev pytest -q`.

## Running the pipeline on real data

```bash
uv run itemizer ui                         # local upload page on http://127.0.0.1:8899 (this machine only)
uv run itemizer run --export <file.xlsx>   # another export
uv run itemizer run --set train            # the dataset's TRAIN notes, for development
uv run itemizer run                        # all rows of the dataset, once TEST is frozen
uv run itemizer evaluate                   # score a run on all rows against TEST
uv run itemizer acceptance d3              # write the D1, D2 and D3 status page
uv run itemizer doctor                     # check the setup with no model calls
```

The key goes in `.env` as `CLAUDE_API_KEY=<key>`; with it, a fresh clone itemizes any uploaded workbook in both modes. The team's dataset, needed only for the accuracy evaluation, goes in the project root under any name (it is found by its content), with its `data/` folder. Git ignores both, along with everything under `data/`. To try another model, add one entry to `config/models.yaml` and compare with `itemizer compare-models` (see `architecture/docs/11-data-contracts.md`). The weekly procedure for accountants is the skill `skills/itemizer-weekly-review/SKILL.md`.

## Running the public site on synthetic data

The site shows every run, upload and download under its project folder's data root. In a checkout that holds the client's export, those include real runs. A site handed to visitors runs from a separate folder that holds only synthetic data:

```bash
uv run itemizer public-root ../itemizer-public   # write it once; run it again after changing settings or categories
uv run itemizer ui --root ../itemizer-public --port 8920 \
  --public-host i2ai-itemizer.bottomuplabs.com --public-host i2ai-agent.bottomuplabs.com
```

`itemizer public-root` writes the settings, a synthetic dataset with its split and scan, a category list and worked examples that point at synthetic notes, and `samples/sample_export.xlsx`. Runs and uploads already in the folder are kept. It refuses a folder that holds a project that is not synthetic.

Set these in the environment of `itemizer ui`:

| Variable | What it does |
|---|---|
| `ITEMIZER_SITE_PASSWORD_FILE` (or `ITEMIZER_SITE_PASSWORD`) | The shared password. With `--public-host` the site will not start without it |
| `ITEMIZER_SESSION_SECRET` | Signs the login cookie, so logins survive a restart |
| `CLAUDE_API_KEY` | Live Claude on the Agent page and runs from the Itemize page |
| `ITEMIZER_LIVE_RUNS_PER_SESSION`, `ITEMIZER_LIVE_USD_TOTAL` | Caps on live Agent-page runs, per visitor session and in total (6 and USD 2.00 by default) |

On the Itemize page, **Use the sample export** stores the synthetic sample as an upload and opens its pre-check. The sample is `samples/sample_export.json` in the repository (14 notes from `synthetic/adversarial_v1.json`, 17 rows), written as a workbook with the same bytes every time. Runs on it use the run budget in `config/run.yaml`.

