from app.layout import Block, Line
from app.track import Tracker

CODE = ["class Cart:", "    def total(self):", "        value = 0", "        for item in self.items:",
        "            value += item.price", "        return value"]


def block(lines):
    return Block([Line(line, 0.9) for line in lines], True)


def test_indent_is_kept_when_scrolled_down():
    tracker = Tracker()
    tracker.add([block(CODE[:4])])
    tracker.add([block([line[8:] for line in CODE[2:]])])  # 안쪽 줄만 보여 기준이 달라짐
    assert tracker.documents[0].text == "\n".join(CODE)


def test_indent_is_kept_when_scrolled_up():
    tracker = Tracker()
    tracker.add([block([line[8:] for line in CODE[2:]])])
    tracker.add([block(CODE[:5])])
    assert tracker.documents[0].text == "\n".join(CODE)


def test_changed_indent_of_one_line_is_not_a_shift():
    tracker = Tracker()
    tracker.add([block(CODE)])
    tracker.add([block(CODE[:-1] + ["            return value"])])
    assert tracker.documents[0].text.split("\n")[:5] == CODE[:5]
