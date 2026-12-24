# Lecture Notes

강의 화면의 코드와 글자는 원문 그대로 추출하고, 설명은 받아써서 요약한 뒤, 둘을 시간순으로 묶어 마크다운 노트로 만드는 데스크톱 앱입니다. 맥과 윈도우 지원을 목표로 하며, 글자 추출과 음성 인식은 사용자의 컴퓨터에서 하고, 요약은 고른 AI가 합니다. 별도의 서버는 없습니다.

## 현재 상태

| 기능 | 상태 |
|---|---|
| 동영상 파일과 유튜브 링크 입력 | 구현됨 |
| 코드와 글자 추출, 코드 합치기 | 구현됨 |
| 음성 받아쓰기, 화면과 시간 맞추기 | 구현됨 |
| 마크다운 내보내기 | 구현됨 |
| 데스크톱 앱 화면과 맥 설치 파일 | 구현됨 |
| 설명 요약 | 구현됨. Claude와 GPT 구독 CLI로 확인. API, Gemini CLI, 로컬 서버의 실제 호출은 확인하지 않음 |
| 맥 실시간 화면·소리 입력 | 구현됨. 창 하나를 약 35초 녹화하는 것까지 확인. 긴 녹화는 확인하지 않음 |
| 윈도우 실시간 입력과 설치 파일 | 구현됨. 윈도우 PC에서 실행해 보지 않음 |

## 기술 구성

| 구분 | 기술 |
|---|---|
| 언어 | Python 3.11 |
| 영상 처리 | OpenCV |
| 유튜브 내려받기 | yt-dlp |
| 앱 화면 | PySide6 |
| 실시간 입력 | ScreenCaptureKit(맥), Windows Graphics Capture와 WASAPI(윈도우) |
| 글자 추출 | PaddleOCR ([local_ocr](https://github.com/dnova13/ocr-fast-api)) |
| 음성 인식 | Faster-Whisper (Whisper large-v3-turbo) |
| 요약 | [AI 셀렉터](https://github.com/dnova13/ai-benchmark)로 구독 CLI, API, 로컬 서버 연결 |
| 저장 | SQLite |
| 설치 파일 | PyInstaller, Inno Setup(윈도우) |
| 테스트 | pytest |

## 설치

[uv](https://docs.astral.sh/uv/)가 필요합니다.

```bash
uv sync
```

OCR 모델과 음성 인식 모델(약 1.6GB)은 처음 실행할 때 한 번 내려받습니다.

요약에는 AI 연결이 하나 필요합니다. 요약 없이도 노트는 만들 수 있습니다. 준비 방법은 [AI 연결](#ai-연결)에 있습니다.

## 앱 사용법

```bash
uv run python -m app.ui
```

1. "영상 파일 열기"나 "유튜브 링크"로 강의를 넣거나, "녹화 시작"으로 화면이나 창을 고릅니다. 화면을 고르면 일부만 드래그해서 지정할 수 있습니다.
2. 처리가 끝나면 "노트"와 "시간별 기록"에서 봅니다.
3. AI를 고르고 "요약하기"로 설명을 요약한 뒤, "마크다운으로 저장"으로 내보냅니다.

맥에서 처음 녹화할 때는 시스템 설정의 "개인정보 보호 및 보안 > 화면 및 시스템 오디오 녹음"에서 앱을 허용하고 다시 실행해야 합니다. 녹화는 원본 화면과 소리를 남기지 않습니다.

## AI 연결

처음부터 Claude, GPT, Gemini의 구독 CLI와 API가 등록되어 있어, 아래 준비만 하면 앱에서 골라 쓸 수 있습니다. 앱의 "AI 설정"에서 추가, 연결 확인, 삭제를 합니다.

| 방식 | 준비할 것 |
|---|---|
| Claude 구독 | Claude Code 설치 후 `claude auth login` |
| GPT 구독 | Codex CLI 설치 후 `codex login` |
| Gemini 구독 | [Antigravity CLI](https://antigravity.google/download) 설치 후 `agy login` |
| Claude, GPT, Gemini API | 환경변수 `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY` 중 쓸 것을 설정하고 앱을 다시 켜기. 기본 모델은 `claude-opus-5-6`, `gpt-6.2-sol`, `gemini-3.8-flash`이며, 다른 모델은 "AI 설정"에서 추가 |
| 그 밖의 모델 | Ollama, LM Studio, vLLM 같은 서버를 켜고 "AI 설정"에서 주소와 모델을 넣어 추가 |

- 요약하면 받아쓴 설명과 화면에 나온 영어 용어를 고른 AI로 보냅니다. 화면 이미지와 소리는 보내지 않습니다.
- API는 사용량만큼 요금이 나옵니다. 구독 CLI가 실패해도 API로 저절로 바꾸지 않습니다.
- 클라우드 API 키는 환경변수에서만 읽고 앱에 저장하지 않습니다. 맥 앱은 로그인 셸의 설정(`~/.zshrc` 등)에서 읽습니다. 로컬 서버의 키만 기록 폴더의 `ai.db`에 저장합니다.
- 앱은 AI 서버나 모델을 설치하지 않습니다.

## 명령줄 사용법

동영상에서 화면의 글자와 말소리를 추출해 `data/notes.db`에 저장하고, 시간대별로 묶어 보여줍니다.

```bash
uv run python -m app.main extract 강의.mp4
```

유튜브 링크도 넣을 수 있습니다. 링크는 따옴표로 감쌉니다. 유튜브 외의 주소는 받지 않습니다.

```bash
uv run python -m app.main extract "https://www.youtube.com/watch?v=영상번호" --minutes 5
```

내려받은 영상은 임시 폴더에 두고 처리가 끝나면 지웁니다.

저장된 결과를 다시 봅니다.

```bash
uv run python -m app.main list
uv run python -m app.main show 1
```

요약하고 마크다운으로 저장합니다. `--ai`를 빼면 등록된 첫 번째 AI를 씁니다.

```bash
uv run python -m app.main ai
uv run python -m app.main summarize 1 --ai "Claude (구독 CLI)"
uv run python -m app.main export 1 -o 노트.md
```

`extract` 옵션:

| 옵션 | 설명 |
|---|---|
| `--minutes 숫자` | 앞에서부터 이만큼(분)만 처리 |
| `--region x,y,w,h` | 이 영역만 분석 (영상 픽셀 기준) |
| `--ignore x,y,w,h` | 변화 감지와 글자 추출에서 뺄 영역. 강사 얼굴 화면 등에 사용하며 여러 번 지정 가능 |
| `--scenes-dir 폴더` | 고른 장면을 이미지로 저장 (확인용) |
| `--no-ocr` | 글자 추출 없이 장면만 고르기 |
| `--no-speech` | 말소리는 받아쓰지 않기 |
| `--language 언어` | 말소리 언어. 기본은 `ko`, 영어는 `en`, 자동은 `auto` |
| `--stt-device 장치` | 받아쓰기 장치. 기본은 `auto`, 맥 GPU에서 문제가 생기면 `cpu` |
| `--rec-model 이름` | 글자 인식 모델 변경 |

## 테스트

```bash
uv run pytest
```

## 설치 파일 만들기

맥은 `dist/`에 앱과 DMG가 만들어집니다.

```bash
uv run pyinstaller packaging/lecture-notes.spec --noconfirm
packaging/make-dmg.sh
```

윈도우 설치 파일은 윈도우에서만 만들 수 있습니다. 같은 `pyinstaller` 명령 뒤에 [Inno Setup](https://jrsoftware.org/isinfo.php)으로 `packaging/windows.iss`를 실행합니다. GitHub에 올리면 `.github/workflows/build.yml`이 두 운영체제의 설치 파일을 만듭니다.

앱에는 개발자 서명이 없어, 다른 컴퓨터에서 처음 열 때 운영체제의 경고가 나옵니다. 맥 앱은 빌드에 쓴 파이썬이 지원하는 버전 이상의 macOS에서만 실행됩니다.

## 제한 사항

- 복제 방지(DRM)가 걸린 영상은 지원하지 않습니다.
- OCR은 `l`과 `1`, `O`와 `0`처럼 비슷한 글자를 혼동할 수 있습니다. 자동으로 고치지 않습니다.
- `__init__`처럼 이어진 밑줄은 개수가 줄어들 수 있습니다. 코드 사이의 빈 줄은 저장되지 않습니다.
- 코드 위에 다른 창이나 메뉴가 뜨면 코드의 일부가 빠지거나 다른 글자가 섞일 수 있습니다.
- 받아쓴 설명은 영어 용어를 한글로 적거나 잘못 들을 수 있습니다.
- 창을 골라 녹화할 때 그 창이 다른 창에 완전히 가려지면, 운영체제가 창을 다시 그리지 않아 그동안의 화면이 빠집니다. 소리는 계속 기록됩니다.
- 손글씨보다 타이핑된 코드와 슬라이드에 맞춰져 있습니다.
- 유튜브 약관은 허락 없는 내려받기를 제한합니다. 직접 올린 영상이나 내려받기가 허락된 영상에 사용하십시오.
- 강의 사이트의 약관을 확인하고, 노트는 개인 학습용으로만 사용하십시오.

## 문서

- [설계 문서](DESIGN.md)
