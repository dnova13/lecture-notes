"""명령줄: 영상 처리, 기록 보기, 요약, 마크다운 저장."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app import notes
from app.ai import AI, AIError, describe
from app.detect import Rect
from app.paths import default_db
from app.pipeline import Options, pick_scenes, process, save_image
from app.sources.file import VideoOpenError
from app.sources.youtube import YoutubeError
from app.store import Store
from app.summarize import SummaryError, summarize


def rect(value: str) -> Rect:
    try:
        x, y, w, h = (int(v) for v in value.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("x,y,w,h 형식의 정수여야 합니다") from None
    if x < 0 or y < 0 or w <= 0 or h <= 0:
        raise argparse.ArgumentTypeError("x, y는 0 이상, w, h는 1 이상이어야 합니다")
    return x, y, w, h


def minutes(value: str) -> float:
    try:
        number = float(value)
    except ValueError:
        number = 0
    if not 0 < number < float("inf"):
        raise argparse.ArgumentTypeError("0보다 큰 숫자여야 합니다")
    return number


def load(store: Store, lecture_id: int) -> notes.Notes:
    found = notes.load(store, lecture_id)
    if found is None:
        sys.exit(f"강의 {lecture_id}번이 없습니다.")
    return found


def extract(args: argparse.Namespace) -> None:
    options = Options(args.minutes, args.region, tuple(args.ignore), args.rec_model, not args.no_speech,
                      None if args.language == "auto" else args.language, args.stt_device, args.scenes_dir)
    if args.no_ocr:
        for number, scene in enumerate(pick_scenes(Path(args.video), options), 1):
            print(f"{number}. {notes.clock(scene.started_at)} ~ {notes.clock(scene.captured_at)}")
            if args.scenes_dir:
                save_image(args.scenes_dir / f"{number:04d}_{scene.captured_at:08.1f}.png", scene.image)
        return
    shown = None

    def report(message: str, fraction: float | None) -> None:
        nonlocal shown
        line = message if fraction is None else f"{message} {int(fraction * 10) * 10}%"
        if line != shown:
            shown = line
            print(line, flush=True)

    lecture_id = process(args.db, args.video, options, report)
    with Store(args.db) as store:
        print("\n" + notes.timeline(load(store, lecture_id)))
    print(f"\n강의 번호 {lecture_id}")


def show(args: argparse.Namespace) -> None:
    with Store(args.db) as store:
        found = load(store, args.id)
    print(found.title + ("" if found.finished else " (처리가 중간에 멈춤)") + "\n")
    print(notes.timeline(found))


def list_lectures(args: argparse.Namespace) -> None:
    with Store(args.db) as store:
        for row in store.lectures():
            print(f"{row['id']}\t{row['title']}" + ("" if row["finished_at"] else " (처리가 중간에 멈춤)"))


def summary(args: argparse.Namespace) -> None:
    with Store(args.db) as store:
        found = load(store, args.id)
        ai = AI(args.db)
        model = ai.find(args.ai)
        print(f"요약하는 중: {model.name}. {describe(ai, model)}", flush=True)
        result = summarize(found, lambda prompt: ai.ask(model.id, prompt), lambda done, total: print(f"{done}/{total}", flush=True))
        store.save_summary(args.id, model.name, result)
        print("\n" + notes.markdown(load(store, args.id)))


def list_ai(args: argparse.Namespace) -> None:
    for model in AI(args.db).models():
        print(f"{model.name}\t{model.model or '기본 모델'}")


def export(args: argparse.Namespace) -> None:
    with Store(args.db) as store:
        text = notes.markdown(load(store, args.id))
    if args.output:
        args.output.write_text(text, encoding="utf-8")
        print(f"저장했습니다: {args.output}")
    else:
        print(text)


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.main", description=__doc__)
    parser.add_argument("--db", type=Path, default=default_db(), help="기록 파일")
    commands = parser.add_subparsers(required=True)

    p = commands.add_parser("extract", help="동영상에서 화면 글자와 말소리 추출")
    p.add_argument("video", help="동영상 파일 경로 또는 유튜브 링크 (링크는 따옴표로 감싸기)")
    p.add_argument("--minutes", type=minutes, help="앞에서부터 이만큼(분)만 처리")
    p.add_argument("--region", type=rect, help="분석할 영역 x,y,w,h")
    p.add_argument("--ignore", type=rect, action="append", default=[], help="뺄 영역 x,y,w,h (여러 번 가능)")
    p.add_argument("--scenes-dir", type=Path, help="고른 장면을 이미지로 저장할 폴더")
    p.add_argument("--no-ocr", action="store_true", help="장면만 고르기 (파일만 가능)")
    p.add_argument("--no-speech", action="store_true", help="말소리는 받아쓰지 않기")
    p.add_argument("--language", default="ko", help="말소리 언어. ko, en 등. auto면 자동 (기본 ko)")
    p.add_argument("--stt-device", default="auto", choices=["auto", "cpu", "mps", "cuda"], help="받아쓰기 장치")
    p.add_argument("--rec-model", help="글자 인식 모델 이름")
    p.set_defaults(run=extract)

    p = commands.add_parser("list", help="강의 목록")
    p.set_defaults(run=list_lectures)

    p = commands.add_parser("show", help="시간별 기록 보기")
    p.add_argument("id", type=int, help="강의 번호")
    p.set_defaults(run=show)

    p = commands.add_parser("summarize", help="AI로 요약하기")
    p.add_argument("id", type=int, help="강의 번호")
    p.add_argument("--ai", help="등록된 AI 이름 (기본: 첫 번째). ai 명령으로 봅니다")
    p.set_defaults(run=summary)

    p = commands.add_parser("ai", help="등록된 AI 목록")
    p.set_defaults(run=list_ai)

    p = commands.add_parser("export", help="마크다운 노트 만들기")
    p.add_argument("id", type=int, help="강의 번호")
    p.add_argument("--output", "-o", type=Path, help="저장할 파일. 없으면 화면에 출력")
    p.set_defaults(run=export)

    args = parser.parse_args()
    try:
        args.run(args)
    except (VideoOpenError, YoutubeError, SummaryError, AIError) as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        sys.exit("멈췄습니다.")


if __name__ == "__main__":
    main()
