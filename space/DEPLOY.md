# Deploy the agent demo

The app is `space/app.py` (Gradio). `space/build_space.py` assembles a self-contained Space folder from this repo: the app, the `itemizer` source, the agent prompt, the category list without note fingerprints, the synthetic notes, the recorded Claude Haiku turns and the evaluation summaries. It copies no client data (the repo holds none), and it refuses to finish if a spreadsheet or `.env` file ends up in the target.

Smoke-tested locally on 2026-11-30 with gradio 6.32.0 and Python 3.12. Replay, rules-planner and failing-model modes ran through the Gradio client API. Replay refused an unrecorded note, and live mode refused without a secret. **Live at <https://i2ai-agent.bottomuplabs.com/>**, self-hosted behind a Cloudflare tunnel in live mode (6 runs per session, USD 2.00 in total); see *Self-hosting behind a tunnel* below. The same bundle can also be deployed as a Hugging Face Space (steps 1–3).

## 1. Create the Space (once)

1. Sign in at <https://huggingface.co> and choose **New Space**.
2. Owner: your account or a team organisation. Name: `freight-itemizer-agent`. SDK: **Gradio**. Hardware: **CPU basic** (free). Visibility: **Public**.
3. Install the client and log in with a token that has *write* access (Settings → Access Tokens):

   ```bash
   pip install -U "huggingface_hub[cli]"
   huggingface-cli login
   ```

## 2. Build and push

From the repo root:

```bash
uv run python space/build_space.py /tmp/freight-itemizer-space
cd /tmp/freight-itemizer-space
git init -b main
git remote add origin https://huggingface.co/spaces/<owner>/freight-itemizer-agent
git add . && git commit -m "Freight Invoice Itemizer agent demo"
git push -f origin main        # the first push replaces the Space's placeholder README
```

Or, without git:

```bash
huggingface-cli upload <owner>/freight-itemizer-agent /tmp/freight-itemizer-space . --repo-type=space
```

The Space builds from `requirements.txt` and the metadata at the top of `README.md` (`sdk: gradio`, `sdk_version: 6.32.0`, `app_file: app.py`). The first build takes a few minutes. It runs in **Replay** mode with no secret.

## 3. Optional: live mode

Live mode calls Claude Haiku 5.5 with the visitor's pasted note. Turn it on only if the team accepts the cost and the risk that a visitor pastes real data:

1. Space → **Settings → Variables and secrets → New secret**: `ANTHROPIC_API_KEY` = a key with a low spend limit on the Anthropic console.
2. Optional variables: `ITEMIZER_LIVE_RUNS_PER_SESSION` (default 6) and `ITEMIZER_LIVE_USD_TOTAL` (default 2.00, for the life of the Space process). Each live run costs about USD 0.002–0.004 on Haiku.
3. Restart the Space. The page then says "Live mode: available".

## 4. After deploying

* Put the Space URL in the repo README ("Hosted app" link), on the poster (the marked QR spot), and in the repo's About → Website field.
* Check the page from a phone, since judges will scan the QR code.
* To update: rebuild with `build_space.py` into the same folder, commit and push again.

## Run it locally

```bash
uv venv /tmp/space-venv && VIRTUAL_ENV=/tmp/space-venv uv pip install -r space/requirements.txt
/tmp/space-venv/bin/python space/app.py      # serves http://127.0.0.1:7860 by default
```

The app uses the repo's own files when run from `space/`, and the bundled copies when run from a built Space folder.

## Self-hosting behind a tunnel

How the current deployment runs:

1. Build the bundle outside the repo: `uv run python space/build_space.py ~/i2ai_itemizer-space`, then create its venv: `uv venv -p 3.12 .venv && VIRTUAL_ENV=$PWD/.venv uv pip install -r requirements.txt`.
2. Start it on `127.0.0.1:7860` with `CLAUDE_API_KEY` (or `ANTHROPIC_API_KEY`) in the environment, plus `ITEMIZER_LIVE_RUNS_PER_SESSION=6` and `ITEMIZER_LIVE_USD_TOTAL=2.00`. Bind to `127.0.0.1` only.
3. Add an ingress rule to the Cloudflare tunnel config (`hostname: <name>` → `service: http://127.0.0.1:7860`), run `cloudflared tunnel route dns <tunnel> <name>`, and restart the tunnel.

The app is only up while that machine is awake and both processes run. The spend cap resets when the app restarts.
