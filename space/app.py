"""The agent page on its own, for a Hugging Face Space or a quick local look: `python space/app.py`.

The page itself is `itemizer.ui.agent_page.build`, which the full site (`itemizer ui`) also mounts at /agent. Modes,
live-mode caps and the key it reads are described there. Every note it ships with is synthetic.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE if (HERE / "src" / "itemizer").exists() else HERE.parent  # a built Space bundle, or the repo itself
sys.path.insert(0, str(ROOT / "src"))

from itemizer.ui.agent_page import build, theme  # noqa: E402

if __name__ == "__main__":
    build(ROOT).queue(default_concurrency_limit=4).launch(server_name=os.environ.get("GRADIO_SERVER_NAME", "127.0.0.1"), theme=theme())
