"""The site. Every action calls a function the command line also uses, so the pages hold no business logic.

`itemizer ui` binds to 127.0.0.1. With no `--public-host` it answers to this machine's names only and needs no password.
Each `--public-host` adds a name it answers to, and then a shared password (ui/auth.py) is required for every page. In both
cases the gate refuses another site's Host, and an Origin from elsewhere on anything that changes state, so a web page
open in the same browser cannot start a paid run.
"""
from __future__ import annotations

import collections
import hashlib
import json
import os
import re
import secrets
import tempfile
from collections.abc import Sequence
from pathlib import Path

from fastapi import FastAPI, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from .. import acceptance, algorithms, kpi, pipeline, public_root
from ..bootstrap.data import ContractError, load_config
from . import auth, guardrails, menu
from .jobs import JobBusy, JobRunner

MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # ui.max_upload_mb in the catalog; a constant until add-configuration-registry
_LOCAL_HOSTS = ("127.0.0.1", "localhost")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_RECENT_RUNS = 10
_SESSION_HOURS = 12
REPO_URL = "https://github.com/Harsh-Sahay009/i2ai-Project-H"


def _host_name(value: str) -> str:
    return auth.host_name(value)


def create_app(root: Path, public_hosts: Sequence[str] = (), password: str | None = None, session_secret: str | None = None,
               agent: bool = True) -> FastAPI:
    """The site. A public host without a password is refused here as well as on the command line, so it fails closed."""
    public_hosts = tuple(dict.fromkeys(name.strip().lower() for name in public_hosts if name.strip()))
    if public_hosts and not password:
        raise ContractError(f"a public host needs a password: set {auth.PASSWORD_ENV} or {auth.PASSWORD_FILE_ENV}.")
    app = FastAPI(title="Freight Invoice Itemizer", docs_url=None, redoc_url=None, openapi_url=None)
    templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
    runner = JobRunner(root)
    app.state.runner = runner
    data_root = root / load_config(root / pipeline.CONFIG).data_root
    uploads = data_root / "uploads"
    secret = session_secret or os.environ.get(auth.SECRET_ENV) or secrets.token_urlsafe(32)
    token = auth.session_token(password, secret) if password else None
    failed = auth.FailedLogins()
    app.state.failed_logins = failed

    def page(request: Request, name: str, status_code: int = 200, **context) -> HTMLResponse:
        context.setdefault("menu", menu.menu_html(menu.active_item(request.url.path), logout=token is not None))
        return templates.TemplateResponse(request, name, {"menu_css": menu.CSS, "local_only": not public_hosts, **context},
                                          status_code=status_code)

    def names() -> dict[str, str]:
        path = uploads / "index.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def remember(sha256: str, file_name: str) -> None:
        known = names()
        known[sha256] = file_name
        (uploads / "index.json").write_text(json.dumps(known, sort_keys=True), encoding="utf-8")

    def sample_export() -> Path:
        """The synthetic sample export: the public folder's own copy, or one written under the data root from the committed JSON."""
        own = root / public_root.SAMPLE_XLSX
        return own if own.is_file() else public_root.write_sample_workbook(data_root / "samples" / "sample_export.xlsx")

    def upload_path(sha256: str) -> Path:
        if not _SHA256.fullmatch(sha256):
            raise ContractError("That is not an uploaded file.")
        path = uploads / f"{sha256}.xlsx"
        if not path.is_file():
            raise ContractError("That file has not been uploaded.")
        return path

    # the gate sits inside the session middleware, which must run first to read the cookie
    app.add_middleware(auth.SiteGate, hosts=_LOCAL_HOSTS + public_hosts, token=token)
    app.add_middleware(SessionMiddleware, secret_key=secret, session_cookie="itemizer_session", max_age=_SESSION_HOURS * 3600,
                       same_site="lax", https_only=bool(public_hosts))

    @app.get("/login", response_class=HTMLResponse)
    def login_page(request: Request, next: str = "/"):
        if token is None:
            return RedirectResponse("/", status_code=303)
        return page(request, "login.html", menu="", next=auth.safe_next(next))

    @app.post("/login")
    def login(request: Request, password_given: str = Form("", alias="password"), next: str = Form("/")):
        if token is None:
            return RedirectResponse("/", status_code=303)
        ip = auth.client_ip(request)
        if failed.blocked(ip):
            return page(request, "login.html", 429, menu="", next=auth.safe_next(next), message="Too many wrong passwords. Try again in a few minutes.")
        if not auth.password_matches(password_given, password):
            failed.record(ip)
            return page(request, "login.html", 401, menu="", next=auth.safe_next(next), message="That password is not right.")
        failed.clear(ip)
        request.session.clear()
        request.session["auth"] = token
        return RedirectResponse(auth.safe_next(next), status_code=303)

    @app.get("/logout")
    def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/login" if token else "/", status_code=303)

    @app.exception_handler(JobBusy)
    async def busy(request: Request, exc: JobBusy):
        return page(request, "error.html", 409, message=str(exc), job_id=exc.job.id)

    @app.exception_handler(ContractError)
    async def stopped(request: Request, exc: ContractError):
        return page(request, "error.html", 400, message=str(exc))

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception):
        return page(request, "error.html", 500, message=f"An unexpected {type(exc).__name__}. Its message is hidden because it can quote a note.")

    def recent_runs(limit: int | None = _RECENT_RUNS) -> list[dict]:
        known = names()
        lines = []
        folders = [path.parent for path in (data_root / "runs").glob("run_*/row_results.json")]
        for folder in sorted(folders, key=lambda path: (path / "row_results.json").stat().st_mtime_ns, reverse=True)[:limit]:
            try:
                manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
                rows = json.loads((folder / "row_results.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            lines.append({"run_id": folder.name, "file": known.get(manifest.get("dataset_sha256"), "the dataset file"), "set": manifest.get("set_name"),
                          "algorithm": algorithms.SHORT.get(manifest.get("algorithm", "pipeline"), "?"),
                          "model": (manifest.get("model") or {}).get("name", "?"),
                          "rows": len(rows), "outcomes": dict(sorted(collections.Counter(row["outcome"] for row in rows).items()))})
        return lines

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        return page(request, "home.html", runs=recent_runs(), max_mb=MAX_UPLOAD_BYTES // (1024 * 1024), choices=algorithms.LABELS)

    @app.post("/uploads")
    async def upload(file: UploadFile | None = None, algorithm: str = Form("pipeline")):
        algorithm = algorithms.check(algorithm)
        if file is None or not file.filename:
            raise ContractError("Choose a file first.")
        if not file.filename.lower().endswith(".xlsx"):
            raise ContractError("Only .xlsx files can be uploaded.")
        uploads.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        handle, temp = tempfile.mkstemp(dir=uploads, suffix=".part")
        size = 0
        try:
            with os.fdopen(handle, "wb") as stream:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_UPLOAD_BYTES:
                        raise ContractError(f"That file is over the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit.")
                    digest.update(chunk)
                    stream.write(chunk)
            sha256 = digest.hexdigest()
            os.replace(temp, uploads / f"{sha256}.xlsx")  # named by its content, so a file name never reaches a path
        finally:
            Path(temp).unlink(missing_ok=True)
        remember(sha256, file.filename)
        return RedirectResponse(f"/uploads/{sha256}" + ("" if algorithm == "pipeline" else f"?algorithm={algorithm}"), status_code=303)

    @app.post("/uploads/sample")
    def use_sample(algorithm: str = Form("pipeline")):
        """The synthetic sample export, stored as if it had been uploaded, so a visitor without an export can run it."""
        algorithm = algorithms.check(algorithm)
        data = sample_export().read_bytes()
        sha256 = hashlib.sha256(data).hexdigest()
        uploads.mkdir(parents=True, exist_ok=True)
        if not (uploads / f"{sha256}.xlsx").is_file():
            (uploads / f"{sha256}.xlsx").write_bytes(data)
        remember(sha256, public_root.SAMPLE_NAME)
        return RedirectResponse(f"/uploads/{sha256}" + ("" if algorithm == "pipeline" else f"?algorithm={algorithm}"), status_code=303)

    @app.get("/sample_export.xlsx")
    def download_sample():
        return FileResponse(sample_export(), media_type=_XLSX, filename="sample_export.xlsx")

    @app.get("/uploads/{sha256}", response_class=HTMLResponse)
    def precheck(request: Request, sha256: str, algorithm: str = "pipeline"):
        path = upload_path(sha256)
        algorithm = algorithms.check(algorithm)
        return page(request, "precheck.html", sha256=sha256, file_name=names().get(sha256, "this file"),
                    report=pipeline.inspect_export(root, path, algorithm=algorithm), algorithm=algorithm, choices=algorithms.LABELS)

    @app.post("/uploads/{sha256}/run")
    def start_run(sha256: str, algorithm: str = Form("pipeline")):
        path = upload_path(sha256)
        algorithm = algorithms.check(algorithm)
        report = pipeline.inspect_export(root, path, algorithm=algorithm)  # a disabled button is not a check
        if report["stops"]:
            raise ContractError(report["stops"][0])
        job = runner.start(path, names().get(sha256, "this file"), algorithm)
        return RedirectResponse(f"/jobs/{job.id}", status_code=303)

    def job_of(job_id: str):
        job = runner.jobs.get(job_id)
        if job is None:
            raise ContractError("That run is not known. The list of runs is under Runs & KPIs.")
        return job

    @app.get("/jobs/{job_id}", response_class=HTMLResponse)
    def job_page(request: Request, job_id: str):
        job = job_of(job_id)
        return page(request, "job.html", job=job, algorithm_label=algorithms.LABELS[job.algorithm])

    @app.get("/jobs/{job_id}/status")
    def job_status(job_id: str):
        return JSONResponse(job_of(job_id).status())

    @app.get("/runs/{run_id}", response_class=HTMLResponse)
    def run_page(request: Request, run_id: str):
        manifest, rows, notes = pipeline.read_run(data_root, run_id)
        outcomes = dict(sorted(collections.Counter(row.outcome for row in rows).items()))
        reasons = dict(sorted(collections.Counter(row.outcome_reason for row in rows).items()))
        whole_dataset = manifest.split_sha256 is not None and manifest.set_name == "all" and manifest.limit is None
        snapshot = None
        path = kpi.snapshot_path(data_root, run_id, "d3")
        if whole_dataset and path.exists():
            stored = json.loads(path.read_text(encoding="utf-8"))
            if stored["results_sha256"] == kpi.results_digest(notes):  # a score on other answers is not this run's
                snapshot = stored
        return page(request, "run.html", run_id=run_id, model=manifest.model.get("name"), algorithm_label=algorithms.LABELS[manifest.algorithm], rows=len(rows), outcomes=outcomes, reasons=reasons,
                    coverage=kpi.coverage(rows), whole_dataset=whole_dataset, snapshot=snapshot, file=names().get(manifest.dataset_sha256, "the dataset file"))

    @app.post("/runs/{run_id}/evaluate")
    def score(run_id: str):
        pipeline.evaluate_run(root, run_id)  # --extra-peek stays on the command line, so it is never one click
        return RedirectResponse(f"/runs/{run_id}", status_code=303)

    @app.get("/runs/{run_id}/download")
    def download(run_id: str):
        pipeline.read_run(data_root, run_id)  # checks the id's pattern before any path is built from it
        return FileResponse(data_root / "runs" / run_id / "itemized.xlsx", media_type=_XLSX, filename=f"itemized_{run_id}.xlsx")

    @app.get("/runs", response_class=HTMLResponse)
    def runs_page(request: Request):
        return page(request, "runs.html", runs=recent_runs(None), comparison=algorithms.comparison_table(root), repo_url=REPO_URL)

    @app.get("/status", response_class=HTMLResponse)
    def status_page(request: Request):
        summary = acceptance.d3_check(root)
        text = Path(summary["page"]).read_text(encoding="utf-8")
        nav = f"<style>{menu.CSS}</style>" + menu.menu_html("runs", logout=token is not None)
        return HTMLResponse(text.replace("<body>", f"<body>{nav}", 1))

    @app.get("/guardrails", response_class=HTMLResponse)
    def guardrails_page(request: Request):
        return page(request, "guardrails.html", result=guardrails.headline(root), repo_url=REPO_URL)

    @app.get("/about", response_class=HTMLResponse)
    def about_page(request: Request):
        return page(request, "about.html", repo_url=REPO_URL, synthetic_only=public_root.is_synthetic(root))

    if agent:
        _mount_agent(app, root, menu.menu_html("agent", logout=token is not None))
    return app


def _mount_agent(app: FastAPI, root: Path, header: str) -> None:
    """The agent page at /agent, behind the same gate. Without gradio installed, /agent says how to add it."""
    try:
        import gradio as gr

        from .agent_page import FORCE_LIGHT, build, theme
    except ImportError:
        @app.get("/agent", response_class=PlainTextResponse)
        def no_agent():
            return PlainTextResponse("The agent page needs the `ui` extra: uv sync --extra ui", status_code=503)
        return
    blocks = build(root, header=header).queue(default_concurrency_limit=4)
    gr.mount_gradio_app(app, blocks, path="/agent", css=menu.CSS, theme=theme(), js=FORCE_LIGHT, footer_links=[], ssr_mode=False,
                        show_error=False)
