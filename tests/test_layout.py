from app.layout import Box, is_code, layout
from app.track import Tracker, key
from tests.synth import CODE


def box(text, x, y, cell=10, h=20):
    return Box(text, 0.9, x, y, x + len(text) * cell, y + h)


def code_boxes(text, x=100, y=100, pitch=30):
    return [box(line.strip(), x + (len(line) - len(line.lstrip())) * 10, y + i * pitch)
            for i, line in enumerate(text.split("\n")) if line.strip()]


def texts(boxes, height=0):
    return [b.text for b in layout(boxes, height)]


PLAIN = "\n".join(line for line in CODE.split("\n") if line)


def test_code_keeps_indentation_and_stays_whole():
    blocks = layout(code_boxes(CODE))
    assert [b.text for b in blocks] == [PLAIN]
    assert blocks[0].code


def test_side_by_side_panels_are_separated():
    chat = "\n".join(["Could you make it easier", "to switch certificates?", "", "Here are the changes"])
    boxes = code_boxes(CODE) + code_boxes(chat, x=900, y=105)
    assert texts(boxes) == [PLAIN, chat.replace("\n\n", "\n")]


def test_menu_above_panels():
    menu = [box(t, 100 + i * 300, 10) for i, t in enumerate(["PRICING", "FEATURES", "BLOG", "FORUM"])]
    result = texts(menu + code_boxes(CODE) + code_boxes("a panel\nof words", x=900))
    assert result[1:] == [PLAIN, "a panel\nof words"]
    assert result[0].split() == ["PRICING", "FEATURES", "BLOG", "FORUM"]


def test_line_numbers_are_dropped():
    numbers = [box(str(i + 9), 40, 100 + i * 30) for i in range(8)]
    assert texts(code_boxes(CODE) + numbers) == [PLAIN]


def test_numbers_in_text_are_kept():
    assert texts([box("3", 100, 0), box("apples", 130, 0), box("pears", 100, 30)]) == ["3  apples\npears"]


def test_browser_bar_is_dropped_but_title_is_kept():
    bar = [box("Cursor - Editor", 60, 10, h=16), box("cursor.com/pricing", 90, 45, h=16)]
    assert texts(bar + [box("Pricing", 100, 200, h=40)], 1080) == ["Pricing"]
    assert texts([box("python.org", 200, 80, 40, 80), box("top", 5, 5, h=16)], 1080) != []
    assert "python.org" in " ".join(texts([box("python.org", 200, 80, 40, 80), box("top", 5, 5, h=16)], 1080))


def test_is_code():
    assert is_code(["import os", "x = 1"])
    assert not is_code(["바이브 코딩은 말로 프로그램을 만드는 방식입니다.", "결과를 보고 고칩니다."])
    assert not is_code(["Welcome to Cursor", "The AI Code Editor"])
    assert not is_code(["x", "A시크릿 모드(창 5개)"])
    assert not is_code(["찾아보기(R)"])
    assert is_code(["# 합계", 'print("안녕 하세요")', "total = 0  # 더할 값"])


def test_editor_is_split_from_text_around_it():
    names = ["72", "73", "74", "B0", "76", "77", "78"]  # B0은 75를 잘못 읽은 것
    numbers = [box(n, 40, 100 + i * 30) for i, n in enumerate(names)]
    boxes = [box("mod.rs", 10, 70)] + code_boxes(PLAIN) + numbers + [box("Accept", 10, 310)]
    assert texts(boxes) == ["mod.rs", PLAIN, "Accept"]


def feed(*texts):
    tracker = Tracker()
    changes = [tracker.add(layout(code_boxes(t))) for t in texts]
    return tracker, changes


def test_typed_code_becomes_one_document():
    lines = PLAIN.split("\n")
    steps = ["\n".join(lines[:2]) + "\n    for n in", "\n".join(lines[:4]), PLAIN]
    tracker, changes = feed(*steps)
    assert [d.text for d in tracker.documents] == [PLAIN]
    assert changes[-1][0].added == lines[4:]


def test_scrolled_code_is_joined():
    lines = [f"value_{c} = load('{c * 3}')" for c in "abcdefghijkl"]
    tracker, _ = feed("\n".join(lines[:7]), "\n".join(lines[4:10]), "\n".join(lines[6:]), "\n".join(lines[:7]))
    assert [d.text for d in tracker.documents] == ["\n".join(lines)]


def test_edit_insert_and_delete_in_the_middle():
    edited = PLAIN.replace("n % 2 == 0", "n % 3 == 0")
    assert feed(PLAIN, edited)[0].documents[0].text == edited
    inserted = PLAIN.replace("    return result", "    result.sort()\n    return result")
    assert feed(PLAIN, inserted)[0].documents[0].text == inserted
    deleted = PLAIN.replace("    result = []\n", "")
    assert feed(PLAIN, deleted)[0].documents[0].text == deleted


def test_repeated_readings_vote_out_ocr_errors():
    good = "self.l4.as_str()"
    tracker, changes = feed(*[f"fn main() {{\n    {x}\n}}" for x in (good, "self,l4,as_str()", good)])
    assert good in tracker.documents[0].text
    assert changes[1] == [] and changes[2] == []
    assert tracker.documents[0].doubtful == []
    tracker, _ = feed(f"x = 1\n{good}", "x = 1\nself,l4,as_str()")
    assert tracker.documents[0].doubtful != []


def test_other_screen_is_other_document():
    tracker, _ = feed(PLAIN, "Welcome to Cursor\nSign Up\nLog In", PLAIN)
    assert len(tracker.documents) == 2


def test_key_ignores_ocr_noise():
    assert key("√ Unlimited  requests") == key("Unlimited requests")
    assert key("__init__") == key("_init_")


def test_window_over_two_panels_does_not_join_them():
    numbers = [box(str(i + 1), 40, 100 + i * 30) for i in range(7)]
    chat = "\n".join(f"chat message {i}" for i in range(7))
    popup = [box("a wide dialog title over both of the panels here with a very long text in it", 200, 60)]
    assert PLAIN in texts(popup + numbers + code_boxes(PLAIN) + code_boxes(chat, x=900))


def test_icon_read_as_symbol_does_not_shift_indent():
    assert PLAIN in texts([box("•", 78, 60)] + code_boxes(PLAIN))
