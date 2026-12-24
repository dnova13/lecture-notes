"""요약에 쓰는 AI 연결. 등록과 호출은 AI 선택 모듈(ai_selector)이 맡습니다.

구독 CLI, 클라우드 API, 로컬 서버를 같은 방식으로 부릅니다. 한 방식이 실패해도 다른 방식으로
저절로 바꾸지 않습니다. 요금이 드는 API가 모르는 사이에 불리지 않게 하기 위해서입니다.
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Coroutine
from contextlib import closing
from pathlib import Path
from typing import Any, TypeVar

from ai_selector import AISelectorService
from ai_selector.adapters import AdapterError
from ai_selector.registry import DuplicateModel
from ai_selector.schemas import AskOptions, AskRequest, ErrorCode, ErrorInfo, ModelCreate, ModelInfo, ModelListRequest
from ai_selector.service import InvalidModel, ModelNotRegistered
from pydantic import ValidationError

from app.pipeline import Cancelled

T = TypeVar("T")
TIMEOUT = 600  # 질문 하나의 제한 시간(초)
KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY")
# 처음부터 등록해 두는 AI. 묶음을 더하면 이미 쓰던 사람의 목록에도 한 번만 추가된다
DEFAULTS = (
    (("claude-cli", "Claude (구독 CLI)", "claude_cli", None), ("gpt-cli", "GPT (구독 CLI)", "codex_cli", None),
     ("gemini-cli", "Gemini (구독 CLI)", "antigravity_cli", None)),
    (("claude-api", "Claude (API)", "claude_api", "claude-opus-5-6"), ("gpt-api", "GPT (API)", "openai_api", "gpt-6.2-sol"),
     ("gemini-api", "Gemini (API)", "gemini_api", "gemini-3.8-flash")),
)
_environment = threading.Lock()
_loaded = False


class AIError(RuntimeError):
    """AI를 쓸 수 없을 때. 내용은 사용자에게 보여줄 문장입니다."""


class AI:
    """등록된 AI 목록과 호출. 화면과 작업 스레드에서 각각 만들어 씁니다."""

    def __init__(self, notes_db: Path, adapters=None):
        path = notes_db.with_name("ai.db")
        first = not path.exists()
        self.service = AISelectorService(path, adapters)
        self._add_defaults(path, first)

    def _add_defaults(self, path: Path, first: bool) -> None:
        with closing(sqlite3.connect(path)) as db:
            done = db.execute("PRAGMA user_version").fetchone()[0]
            if done >= len(DEFAULTS):
                return
            if not first and done == 0:
                done = 1  # 번호를 적기 전 버전. 구독 CLI는 이미 넣었고, 지운 것을 되살리지 않는다
            for group in DEFAULTS[done:]:
                for model_id, name, adapter, model in group:
                    try:
                        self.service.add_model(ModelCreate(id=model_id, name=name, adapter=adapter, model=model))
                    except DuplicateModel:
                        pass  # 사용자가 같은 이름으로 만들어 둔 것을 그대로 쓴다
            db.execute(f"PRAGMA user_version = {len(DEFAULTS)}")

    def models(self) -> list[ModelInfo]:
        return self.service.models()

    def find(self, name: str | None) -> ModelInfo:
        """이름이나 id로 찾습니다. 비우면 첫 번째."""
        models = self.models()
        if not models:
            raise AIError("등록된 AI가 없습니다. AI를 먼저 추가하십시오.")
        if name is None:
            return models[0]
        for model in models:
            if name in (model.id, model.name):
                return model
        raise AIError(f"등록되지 않은 AI입니다: {name}. 등록된 AI: {', '.join(m.name for m in models)}")

    def add(self, name: str, adapter: str, model: str, base_url: str = "", api_key: str = "") -> ModelInfo:
        try:
            return self.service.add_model(ModelCreate(
                name=name, adapter=adapter, model=model or None, base_url=base_url or None, api_key=api_key or None))
        except DuplicateModel:
            raise AIError("같은 이름의 AI가 이미 있습니다.") from None
        except InvalidModel as e:
            raise AIError(str(e)) from None
        except ValidationError as e:  # 입력값이 오류 문장에 섞이지 않게 항목 이름만 알린다
            fields = {"name": "이름", "model": "모델명", "base_url": "서버 주소", "api_key": "API 키"}
            wrong = {fields.get(str(error["loc"][0]), "입력") if error["loc"] else "입력" for error in e.errors()}
            raise AIError(f"{', '.join(sorted(wrong))}을(를) 확인하십시오.") from None

    def delete(self, model_id: str) -> None:
        self.service.delete_model(model_id)

    def list_models(self, adapter: str, base_url: str = "", api_key: str = "", cancel=None) -> list[str]:
        """고를 수 있는 모델. API 키가 없으면 모듈이 알고 있는 목록."""
        try:
            request = ModelListRequest(base_url=base_url or None, api_key=api_key or None)
            return _run(self.service.list_adapter_models(adapter, request.base_url, request.api_key), cancel)
        except AdapterError as e:
            if e.code == ErrorCode.NO_API_KEY and self.service.known_models(adapter):
                return self.service.known_models(adapter)
            raise AIError(e.message) from None
        except InvalidModel as e:
            raise AIError(str(e)) from None
        except ValidationError:
            raise AIError("서버 주소를 확인하십시오.") from None

    def check(self, model_id: str, cancel=None) -> None:
        """쓸 수 없으면 AIError. 질문은 보내지 않습니다."""
        status = _run(self.service.check(model_id), cancel)
        if not status.ready:
            raise _error(status.error)

    def ask(self, model_id: str, prompt: str, cancel: threading.Event | None = None) -> str:
        request = AskRequest(model_id=model_id, prompt=prompt, options=AskOptions(timeout_sec=TIMEOUT))
        try:
            answer = _run(self.service.ask(request), cancel)
        except ModelNotRegistered:
            raise AIError("삭제된 AI입니다. 다른 AI를 고르십시오.") from None
        if not answer.ok:
            raise _error(answer.error)
        return answer.text


def _error(info: ErrorInfo) -> AIError:
    # 모듈의 안내는 웹 서버 기준이라 앱에 맞게 바꾼다
    return AIError(info.message.replace("서버를 다시 시작하세요", "앱을 다시 켜세요"))


def _run(work: Coroutine[Any, Any, T], cancel: threading.Event | None) -> T:
    """cancel이 켜지면 실행 중인 CLI까지 끝내고 Cancelled를 냅니다."""
    load_environment()

    async def main() -> T:
        task = asyncio.ensure_future(work)
        while not task.done():
            await asyncio.wait([task], timeout=0.2)
            if cancel is not None and cancel.is_set() and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                raise Cancelled
        return task.result()

    return asyncio.run(main())


def load_environment(force: bool = False) -> None:
    """파인더로 연 맥 앱은 터미널의 설정을 모릅니다. 로그인 셸에서 CLI 위치와 API 키만 가져옵니다."""
    global _loaded
    with _environment:
        if _loaded and not force:
            return
        _loaded = True
        if not force and (sys.platform != "darwin" or not getattr(sys, "frozen", False)):
            return
        names = ("PATH", *KEYS)
        mark = "__LECTURE_NOTES__"  # 셸 설정이 출력하는 글과 섞이지 않게 구분한다
        script = f"printf '%s\\0' '{mark}'; /usr/bin/env -0"
        try:
            done = subprocess.run([os.environ.get("SHELL", "/bin/zsh"), "-ilc", script], stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=10, start_new_session=True)
        except (OSError, subprocess.TimeoutExpired):
            return
        found = done.stdout.decode(errors="replace").partition(f"{mark}\0")[2]
        values = dict(item.split("=", 1) for item in found.split("\0") if "=" in item)
        for name in names:
            if values.get(name):
                os.environ[name] = values[name]


def describe(ai: AI, model: ModelInfo) -> str:
    """요약하면 글이 어디로 가고 요금이 드는지."""
    info = ai.service.adapter_info(model.adapter)
    if info.access == "local":
        return f"받아쓴 설명을 {model.base_url or info.default_url} 서버로 보냅니다."
    cost = "사용량만큼 요금이 나옵니다" if info.billable else "구독 사용량을 씁니다"
    return f"받아쓴 설명과 화면의 용어를 {info.provider}에 보냅니다. {cost}."
