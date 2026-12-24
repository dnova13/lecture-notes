import pytest

from app.sources.youtube import YoutubeError, is_url, video_url

ID = "abcdefghi_-"


@pytest.mark.parametrize("link", [
    f"https://www.youtube.com/watch?v={ID}",
    f"https://youtube.com/watch?v={ID}&list=PL123&t=90s",
    f"https://m.youtube.com/watch?app=desktop&v={ID}",
    f"https://youtu.be/{ID}?si=share",
    f"https://www.youtube.com/shorts/{ID}",
    f"HTTPS://WWW.YOUTUBE.COM/watch?v={ID}",
])
def test_youtube_links(link):
    assert is_url(link)
    assert video_url(link) == f"https://www.youtube.com/watch?v={ID}"


@pytest.mark.parametrize("link", [
    f"https://vimeo.com/{ID}",
    f"https://youtube.com.evil.com/watch?v={ID}",
    f"https://evil.com/watch?v={ID}&host=youtube.com",
    f"https://www.youtube.com@evil.com/watch?v={ID}",
    "https://www.youtube.com/playlist?list=PL123",
    "https://www.youtube.com/@nadocoding",
    "https://www.youtube.com/watch?v=short",
    "https://[broken",
])
def test_other_links_are_rejected(link):
    with pytest.raises(YoutubeError):
        video_url(link)


def test_file_path_is_not_url():
    assert not is_url("강의.mp4")
    assert not is_url("C:\\강의\\1.mp4")


@pytest.mark.parametrize("message, failures, tries, ok", [
    ("HTTP Error 403: Forbidden", 2, 3, True),
    ("HTTP Error 403: Forbidden", 99, 4, False),
    ("Private video", 99, 1, False),
])
def test_retries_only_when_refused(tmp_path, monkeypatch, message, failures, tries, ok):
    import yt_dlp

    from app.sources import youtube

    calls = []

    class Fake:
        def __init__(self, options):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def extract_info(self, url, **_):
            return {"title": "강의"}

        def process_ie_result(self, info, download):
            calls.append(1)
            if len(calls) <= failures:
                raise yt_dlp.utils.DownloadError(message)
            (tmp_path / "avc1.299.mp4").touch()

    monkeypatch.setattr(yt_dlp, "YoutubeDL", Fake)
    monkeypatch.setattr(youtube, "RETRY_WAIT", 0)
    if ok:
        assert youtube.download("https://youtu.be/Qn4ys6JtPNA", tmp_path).title == "강의"
    else:
        with pytest.raises(youtube.YoutubeError):
            youtube.download("https://youtu.be/Qn4ys6JtPNA", tmp_path)
    assert len(calls) == tries
