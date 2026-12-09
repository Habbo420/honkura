import pytest

from honkura.files.naming import chapter_filename, guess_chapter, natural_key, safe_name


@pytest.mark.parametrize("name, series, number", [
    ("One Series - Chapter 12.cbz", "One Series", 12.0),
    ("One Series v02 c011.5 [Group].cbz", "One Series", 11.5),
    ("One_Series_ch_7.cbz", "One Series", 7.0),
    ("One Series 012.cbz", "One Series", 12.0),
    ("One Series Vol. 3.cbz", "One Series", 3.0),
    ("[Scans] Another Title - c004 (2019).cbr", "Another Title", 4.0),
    ("Just A Name.cbz", "Just A Name", None),
])
def test_guess_chapter(name, series, number):
    g = guess_chapter(name)
    assert g.series == series
    assert g.number == number


def test_chapter_title_from_name():
    assert guess_chapter("Series - Chapter 3 - The Return.cbz").title == "The Return"


def test_chapter_filename():
    assert chapter_filename(12) == "c012.cbz"
    assert chapter_filename(12.5) == "c012.5.cbz"
    assert chapter_filename(3, "en") == "c003-en.cbz"
    assert chapter_filename(1234) == "c1234.cbz"


def test_safe_name():
    assert safe_name('a/b:c*?"<>|d') == "a_b_c______d"
    assert safe_name("  ..  ") == "Untitled"
    assert safe_name("..") == "Untitled"
    assert len(safe_name("x" * 500)) == 120


def test_natural_key():
    assert sorted(["p10.png", "p2.png", "p1.png"], key=natural_key) == ["p1.png", "p2.png", "p10.png"]
