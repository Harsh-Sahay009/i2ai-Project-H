"""The site's top menu. One copy of the links and their style, used by the pages, the status page and the agent page."""
from __future__ import annotations

from html import escape

ITEMS = (("itemize", "Itemize", "/"), ("runs", "Runs & KPIs", "/runs"), ("agent", "Agent", "/agent/"),
         ("guardrails", "Guardrail results", "/guardrails"), ("about", "About", "/about"))
_HREFS = {"agent": "/agent/?__theme=light"}  # the agent page in the same light colours as the rest, whatever the browser prefers

CSS = """
.site-menu { display: flex; flex-wrap: wrap; align-items: baseline; gap: .2em 1.4em; padding: .55em 0 .6em; margin: 0 0 1.2em;
  border-bottom: 2px solid #0b5d73; font: 16px/1.4 Arial, sans-serif; background: transparent; }
.site-menu .site-name { font-weight: bold; color: #222; margin-right: .6em; }
.site-menu a { color: #0b5d73; text-decoration: none; padding-bottom: .15em; }
.site-menu a:hover { text-decoration: underline; }
.site-menu a.active { color: #222; font-weight: bold; border-bottom: 3px solid #0b5d73; }
.site-menu .logout { margin-left: auto; color: #555; font-size: .92em; }
"""


def active_item(path: str) -> str | None:
    """The menu item a path belongs to."""
    if path == "/" or path.startswith(("/uploads", "/jobs")):
        return "itemize"
    if path.startswith(("/runs", "/status")):
        return "runs"
    for key, _, url in ITEMS[2:]:
        if path.rstrip("/") == url.rstrip("/") or path.startswith(url.rstrip("/") + "/"):
            return key
    return None


def menu_html(active: str | None, logout: bool) -> str:
    current = ' class="active" aria-current="page"'
    links = "".join(f'<a href="{_HREFS.get(key, url)}"{current if key == active else ""}>{escape(label)}</a>' for key, label, url in ITEMS)
    end = '<a class="logout" href="/logout">Log out</a>' if logout else ""
    return f'<nav class="site-menu"><span class="site-name">Freight Invoice Itemizer</span>{links}{end}</nav>'
