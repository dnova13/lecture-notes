import asyncio
import os
import sqlite3
import stat
import sys
import threading
import time
from contextlib import closing

import pytest
from ai_selector.adapters import AdapterError, AdapterReply, default_adapters
from ai_selector.adapters.base import Adapter
from ai_selector.schemas import AdapterInfo, ErrorCode

from app import ai as module
from app.ai import AI, AIError, describe
from app.pipeline import Cancelled


class FakeAdapter(Adapter):
    model_required = False

    def __init__(self, name="claude_cli", access="subscription", error=None, wait=0):
        self.info = AdapterInfo(adapter=name, provider="Claude", label=name, access=access, billable=access == "api",
                                can_list_models=True, default_url="http://127.0.0.1:1" if access == "local" else None)
        self.error, self.wait, self.asked, self.stopped = error, wait, 0, False

    async def check(self, model):
        if self.error:
            raise self.error

    async def ask(self, model, request):
        self.asked += 1
        try:
            await asyncio.sleep(self.wait)
        except asyncio.CancelledError:
            self.stopped = True
            raise
        if self.error:
            raise self.error
        return AdapterReply(f"답: {request.prompt}")


@pytest.fixture
def make(tmp_path):
    def build(cli=None, api=None):
        adapters = [cli or FakeAdapter(), FakeAdapter("codex_cli"), FakeAdapter("antigravity_cli"),
                    api or FakeAdapter("claude_api", "api"),
                    FakeAdapter("openai_api", "api"), FakeAdapter("gemini_api", "api"), FakeAdapter("openai_compatible", "local")]
        return AI(tmp_path / "notes.db", adapters)
    return build


def test_cli_first_and_deleted_ones_stay_deleted(make):
    ai = make()
    assert [m.adapter for m in ai.models()] == ["claude_cli", "codex_cli", "antigravity_cli",
                                                "claude_api", "openai_api", "gemini_api"]
    assert ai.ask(ai.find(None).id, "안녕") == "답: 안녕"
    ai.delete("claude-cli")
    assert make().find(None).id == "gpt-cli"
    with pytest.raises(AIError, match="등록되지 않은"):
        ai.find("없음")


def test_old_list_gets_api_once(make, tmp_path):
    ai = make()
    for model_id in ("gpt-cli", "claude-api", "gpt-api", "gemini-api"):
        ai.delete(model_id)
    with closing(sqlite3.connect(tmp_path / "ai.db")) as db:
        db.execute("PRAGMA user_version = 0")  # API가 기본으로 들어가기 전 버전의 파일
    ai.add("GPT (API)", "openai_api", "gpt-mine")
    found = make().models()
    assert [m.id for m in found if m.id.endswith(("-cli", "-api"))] == ["claude-cli", "gemini-cli", "claude-api", "gemini-api"]
    make().delete("claude-api")
    assert "claude-api" not in [m.id for m in make().models()]


def test_missing_key_message(tmp_path, monkeypatch):
    for name in module.KEYS:
        monkeypatch.delenv(name, raising=False)
    ai = AI(tmp_path / "notes.db")
    for model_id, name in zip(("claude-api", "gpt-api", "gemini-api"), module.KEYS):
        with pytest.raises(AIError, match=f"{name}.*앱을 다시 켜세요"):
            ai.ask(model_id, "안녕")


def test_real_module_has_every_connection(tmp_path):
    names = {a.info.adapter for a in default_adapters()}
    assert {"claude_cli", "codex_cli", "antigravity_cli", "claude_api", "openai_api", "gemini_api", "ollama",
            "openai_compatible"} <= names
    AI(tmp_path / "notes.db")


def test_failure_does_not_switch_to_paid_api(make):
    api = FakeAdapter("claude_api", "api")
    ai = make(FakeAdapter(error=AdapterError(ErrorCode.NOT_LOGGED_IN, "로그인하세요.")), api)
    ai.add("다른 API", "claude_api", "claude-opus-5-5")
    with pytest.raises(AIError, match="로그인하세요"):
        ai.ask("claude-cli", "안녕")
    with pytest.raises(AIError, match="로그인하세요"):
        ai.check("claude-cli")
    assert api.asked == 0


def test_cancel_stops_running_ai(make):
    cli, cancel = FakeAdapter(wait=60), threading.Event()
    threading.Timer(0.3, cancel.set).start()
    begin = time.monotonic()
    with pytest.raises(Cancelled):
        make(cli).ask("claude-cli", "안녕", cancel)
    assert time.monotonic() - begin < 5 and cli.stopped


def test_local_server(make):
    ai = make()
    model = ai.add("내 서버", "openai_compatible", "gemma", "192.168.0.5:8000", "secret-key")
    assert model.base_url == "http://192.168.0.5:8000"
    assert "http://192.168.0.5:8000" in describe(ai, model)
    assert "secret-key" not in repr(model) and "secret-key" not in model.model_dump_json()
    for args in (("내 서버", "openai_compatible", "x"), ("새 이름", "openai_compatible", "x", "ftp://a"),
                 ("키", "claude_api", "x", "", "secret-key")):  # 클라우드 키는 저장하지 않는다
        with pytest.raises(AIError) as e:
            ai.add(*args)
        assert "secret-key" not in str(e.value)


def test_describe_tells_cost(make):
    ai = make()
    assert "구독" in describe(ai, ai.find(None))
    assert "요금" in describe(ai, ai.add("다른 API", "claude_api", "claude-opus-5-5"))


@pytest.mark.skipif(sys.platform == "win32", reason="맥 앱에서만 쓰는 기능")
def test_environment_from_login_shell(tmp_path, monkeypatch):
    shell = tmp_path / "shell"
    shell.write_text('#!/bin/sh\necho "환영합니다 PATH=/bad"\nexport PATH="/tools:$PATH" OPENAI_API_KEY="a=b" OTHER=1\nexec /bin/sh -c "$2"\n')
    shell.chmod(shell.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("SHELL", str(shell))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.delenv("OTHER", raising=False)
    module.load_environment(force=True)
    assert os.environ["PATH"] == "/tools:/usr/bin:/bin"
    assert os.environ["OPENAI_API_KEY"] == "a=b"
    assert "OTHER" not in os.environ  # 필요한 것만 가져온다
