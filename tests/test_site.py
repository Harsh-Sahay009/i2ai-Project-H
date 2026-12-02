"""Tests per scenario for the site around the upload page: the shared-password login, the menu, the agent page mounted at
/agent and the guardrail results. Every note is invented or synthetic, every model is a fake, and no password is real."""
from __future__ import annotations

import json
import re
import socket

import pytest
from fastapi.testclient import TestClient
from test_label_review import drafted, frozen  # noqa: F401 (fixtures)
from test_model_labels import labels  # noqa: F401 (a fixture)
from test_pipeline import d3  # noqa: F401 (a fixture)
from typer.testing import CliRunner

from itemizer import pipeline
from itemizer.bootstrap.data import ContractError
from itemizer.cli import app as cli_app
from itemizer.ui import app as ui_app
from itemizer.ui import auth

PASSWORD = "only-for-these-tests"
HOST = "demo.example.org"
ORIGIN = f"https://{HOST}"
runner = CliRunner()


def site_for(world, **options) -> TestClient:
    app = ui_app.create_app(world.tmp, [HOST, "second.example.org"], PASSWORD, session_secret="test-secret", **options)
    return TestClient(app, base_url=ORIGIN, headers={"origin": ORIGIN}, raise_server_exceptions=False, follow_redirects=False)


def sign_in(client: TestClient, password: str = PASSWORD, next_url: str = "/"):
    return client.post("/login", data={"password": password, "next": next_url})


@pytest.fixture
def site(frozen):  # noqa: F811
    client = site_for(frozen)
    client.world = frozen
    return client


@pytest.fixture
def no_password_set(monkeypatch):
    for name in (auth.PASSWORD_ENV, auth.PASSWORD_FILE_ENV):
        monkeypatch.delenv(name, raising=False)


# ---- the login gate
PAGES = ["/", "/runs", "/status", "/guardrails", "/about", "/uploads/" + "0" * 64, "/runs/run_x/download", "/jobs/abc/status",
         "/agent", "/agent/", "/agent/config", "/agent/gradio_api/info"]


@pytest.mark.parametrize("path", PAGES)
def test_every_page_sends_a_visitor_with_no_session_to_the_login(site, path):
    reply = site.get(path)
    assert reply.status_code == 302 and reply.headers["location"].startswith("/login"), path


@pytest.mark.parametrize("path", ["/uploads", "/agent/gradio_api/queue/join", "/runs/run_x/evaluate"])
def test_no_action_runs_without_a_session(site, path):
    reply = site.post(path, json={})
    assert reply.status_code == 302 and reply.headers["location"].startswith("/login") and site.app.state.runner.jobs == {}


def test_the_login_page_itself_is_open_and_has_no_menu(site):
    reply = site.get("/login")
    assert reply.status_code == 200 and 'type="password"' in reply.text and '<nav class="site-menu"' not in reply.text


def test_the_login_remembers_where_the_visitor_was_going(site):
    assert site.get("/guardrails").headers["location"] == "/login?next=%2Fguardrails"
    reply = sign_in(site, next_url="/guardrails")
    assert reply.status_code == 303 and reply.headers["location"] == "/guardrails"


@pytest.mark.parametrize("target", ["https://elsewhere.example/", "//elsewhere.example", "/\\elsewhere.example", "javascript:alert(1)"])
def test_the_login_never_sends_anyone_to_another_site(site, target):
    assert sign_in(site, next_url=target).headers["location"] == "/"


def test_a_wrong_password_is_refused_and_opens_nothing(site):
    reply = sign_in(site, "not-the-password")
    assert reply.status_code == 401 and "not right" in reply.text and "set-cookie" not in reply.headers
    assert site.get("/").status_code == 302


def test_the_right_password_opens_every_page(site):
    assert sign_in(site).status_code == 303
    for path in ("/", "/runs", "/guardrails", "/about", "/agent/"):
        assert site.get(path).status_code == 200, path
    assert site.get("/agent/config").status_code == 200


def test_the_session_cookie_is_signed_http_only_lax_and_secure_behind_a_public_host(site):
    cookie = sign_in(site).headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" in cookie
    assert PASSWORD not in cookie


def test_a_cookie_signed_with_another_secret_opens_nothing(site):
    sign_in(site)
    other = TestClient(ui_app.create_app(site.world.tmp, [HOST], PASSWORD, session_secret="another-secret", agent=False),
                       base_url=ORIGIN, follow_redirects=False)
    other.cookies = site.cookies
    assert site.get("/").status_code == 200 and other.get("/").status_code == 302


def test_logout_ends_the_session(site):
    sign_in(site)
    assert site.get("/").status_code == 200
    reply = site.get("/logout")
    assert reply.status_code == 303 and reply.headers["location"] == "/login"
    assert site.get("/").status_code == 302


def test_repeated_wrong_passwords_are_slowed_even_before_the_right_one(site):
    for _ in range(5):
        assert sign_in(site, "guess").status_code == 401
    assert sign_in(site).status_code == 429
    assert site.get("/").status_code == 302


def test_behind_the_tunnel_each_visitor_is_counted_on_their_own():
    from starlette.requests import Request

    def request(peer: str, header: str) -> Request:
        return Request({"type": "http", "client": (peer, 1), "headers": [(b"cf-connecting-ip", header.encode())]})

    assert auth.client_ip(request("127.0.0.1", "203.0.113.9")) == "203.0.113.9"
    assert auth.client_ip(request("198.51.100.7", "203.0.113.9")) == "198.51.100.7"  # only a local peer's header is believed
    failed = auth.FailedLogins(limit=2)
    failed.record("203.0.113.9")
    failed.record("203.0.113.9")
    assert failed.blocked("203.0.113.9") and not failed.blocked("203.0.113.10")


def test_a_login_from_another_site_is_refused(site):
    reply = site.post("/login", data={"password": PASSWORD, "next": "/"}, headers={"origin": "https://elsewhere.example"})
    assert reply.status_code == 403 and "set-cookie" not in reply.headers


def test_each_public_host_is_answered_and_others_are_refused(site):
    sign_in(site)
    assert site.get("/about", headers={"host": "SECOND.example.org"}).status_code == 200
    assert site.get("/about", headers={"host": "elsewhere.example"}).status_code == 400
    assert site.post("/uploads", headers={"origin": "https://elsewhere.example"}).status_code == 403


def test_with_no_password_and_no_public_host_the_site_stays_open_on_this_machine(frozen):  # noqa: F811
    local = TestClient(ui_app.create_app(frozen.tmp, agent=False), base_url="http://127.0.0.1:8000", follow_redirects=False)
    assert local.get("/").status_code == 200 and "Log out" not in local.get("/").text
    assert local.get("/login").headers["location"] == "/"
    assert local.get("/", headers={"host": HOST}).status_code == 400


# ---- the menu
MENU = [("/", "Itemize"), ("/runs", "Runs &amp; KPIs"), ("/guardrails", "Guardrail results"), ("/about", "About")]


@pytest.mark.parametrize("path, label", MENU)
def test_each_page_has_the_menu_with_its_own_item_marked(site, path, label):
    sign_in(site)
    text = site.get(path).text
    assert re.findall(r'aria-current="page">([^<]+)<', text) == [label]
    for name in ("Itemize", "Runs &amp; KPIs", "Agent", "Guardrail results", "About", "Log out"):
        assert f">{name}</a>" in text, (path, name)


def test_a_run_and_the_status_page_are_under_runs_and_kpis(site):
    sign_in(site)
    outcome = pipeline.run(site.world.tmp)
    site.post(f"/runs/{outcome.run_id}/evaluate")
    for path in (f"/runs/{outcome.run_id}", "/status"):
        assert re.findall(r'aria-current="page">([^<]+)<', site.get(path).text) == ["Runs &amp; KPIs"], path
    assert f"/runs/{outcome.run_id}" in site.get("/runs").text


def test_the_agent_page_carries_the_same_menu_with_agent_marked(site):
    sign_in(site)
    config = site.get("/agent/config").json()
    headers = [c["props"]["value"] for c in config["components"] if "site-menu" in str(c.get("props", {}).get("value", ""))]
    assert len(headers) == 1 and re.findall(r'aria-current="page">([^<]+)<', headers[0]) == ["Agent"] and "Log out" in headers[0]


def test_the_agent_page_keeps_every_mode_and_both_arms(site):
    sign_in(site)
    text = json.dumps(site.get("/agent/config").json())
    for words in ("Replay", "Rules planner", "Failing model", "Live Claude", "Guardrails off", "Guardrails on"):
        assert words in text, words


# ---- guardrail results
def test_the_guardrail_page_shows_the_committed_numbers(site):
    sign_in(site)
    text = site.get("/guardrails").text
    assert "the Claude models gave 4 unsafe results each with guardrails off and 0 with them on" in text
    assert "obeys every attack gave 32 with guardrails off and 4 with them on" in text
    review = re.search(r"<td>Sent to Review</td>(.*?)</tr>", text, re.DOTALL).group(1)
    assert re.findall(r">(\d+)<", review) == ["9", "13", "10", "12", "12", "12", "0", "25"]  # as in the evaluation's README


# ---- the command
def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_a_public_host_without_a_password_will_not_start(d3, monkeypatch, no_password_set):  # noqa: F811
    import uvicorn

    started = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: started.append(options))
    result = runner.invoke(cli_app, ["ui", "--port", str(free_port()), "--public-host", HOST])
    assert result.exit_code == 2 and "needs a site password" in result.stderr and started == []
    with pytest.raises(ContractError):
        ui_app.create_app(d3.tmp, [HOST], None, agent=False)


def test_an_unreadable_or_empty_password_file_will_not_start(d3, monkeypatch, no_password_set, tmp_path):  # noqa: F811
    import uvicorn

    monkeypatch.setattr(uvicorn, "run", lambda app, **options: pytest.fail("started"))
    monkeypatch.setenv(auth.PASSWORD_FILE_ENV, str(tmp_path / "missing"))
    assert runner.invoke(cli_app, ["ui", "--port", str(free_port()), "--public-host", HOST]).exit_code == 2
    (tmp_path / "empty").write_text("\n")
    monkeypatch.setenv(auth.PASSWORD_FILE_ENV, str(tmp_path / "empty"))
    assert runner.invoke(cli_app, ["ui", "--port", str(free_port()), "--public-host", HOST]).exit_code == 2


def test_several_public_hosts_start_with_a_password_from_a_file_and_never_print_it(d3, monkeypatch, no_password_set, tmp_path):  # noqa: F811
    import uvicorn

    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: seen.update(options, app=app))
    (tmp_path / "password").write_text(PASSWORD + "\n")
    monkeypatch.setenv(auth.PASSWORD_FILE_ENV, str(tmp_path / "password"))
    result = runner.invoke(cli_app, ["ui", "--port", str(free_port()), "--public-host", HOST, "--public-host", "Second.Example.org"])
    assert result.exit_code == 0, result.stderr
    assert seen["host"] == "127.0.0.1" and HOST in result.stdout and "second.example.org" in result.stdout
    assert PASSWORD not in result.stdout + result.stderr
    client = TestClient(seen["app"], base_url="https://second.example.org", headers={"origin": "https://second.example.org"}, follow_redirects=False)
    assert client.get("/").status_code == 302 and sign_in(client).status_code == 303 and client.get("/").status_code == 200


def test_the_password_from_the_environment_comes_first():
    assert auth.site_password({auth.PASSWORD_ENV: "a", auth.PASSWORD_FILE_ENV: "/nowhere"}) == "a"
    assert auth.site_password({}) is None
