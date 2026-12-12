"""The instruments joe plays its notes on: fetched once, checked by their sum,
and kept; or a reason, when they cannot be."""

import hashlib
import io
import tarfile

import pytest

from Modules import Sound

FONT = b"a soundfont, as far as these tests go"


def archive(path, member=Sound.FONT_MEMBER, body=FONT):
    """A `.tar.gz` holding `body` as `member`, as the one fetched holds the soundfont."""
    with tarfile.open(path, "w:gz") as files:
        info = tarfile.TarInfo(member)
        info.size = len(body)
        files.addfile(info, io.BytesIO(body))
    return path


@pytest.fixture
def fetched_from(tmp_path, monkeypatch):
    """Instruments fetched from a file here, kept in a folder here, and none named."""
    monkeypatch.delenv("JOE_INSTRUMENTS")
    monkeypatch.setattr(Sound, "KEPT", tmp_path / "Instruments" / "FluidR3_GM.sf2")

    def at(path, sum=None):
        monkeypatch.setattr(Sound, "FONT_URL", path.as_uri())
        monkeypatch.setattr(Sound, "FONT_SUM", sum or hashlib.sha256(path.read_bytes()).hexdigest())

    return at


def test_the_instruments_are_fetched_once_and_kept(tmp_path, fetched_from):
    fetched_from(archive(tmp_path / "font.tar.gz"))
    told = []
    assert Sound.instruments(told.append) == Sound.KEPT and Sound.KEPT.read_bytes() == FONT
    assert told == ["instruments"]
    assert [one.name for one in Sound.KEPT.parent.iterdir()] == ["FluidR3_GM.sf2"]  # nothing half fetched
    fetched_from(tmp_path / "gone.tar.gz", sum="0" * 64)
    assert Sound.instruments(told.append) == Sound.KEPT and told == ["instruments"]


def test_an_archive_that_is_not_the_one_summed_is_not_kept(tmp_path, fetched_from):
    fetched_from(archive(tmp_path / "font.tar.gz"), sum="0" * 64)
    with pytest.raises(Sound.Unfetched, match="not the archive its sum was taken from"):
        Sound.instruments()
    assert list(Sound.KEPT.parent.iterdir()) == []


def test_an_archive_without_the_soundfont_is_not_kept(tmp_path, fetched_from):
    fetched_from(archive(tmp_path / "font.tar.gz", member="something else"))
    with pytest.raises(Sound.Unfetched):
        Sound.instruments()
    assert list(Sound.KEPT.parent.iterdir()) == []


def test_instruments_that_cannot_be_reached_are_said_to_be_fetched_again(tmp_path, fetched_from):
    fetched_from(tmp_path / "gone.tar.gz", sum="0" * 64)
    with pytest.raises(Sound.Unfetched) as raised:
        Sound.instruments()
    said = str(raised.value)
    assert said.startswith("joe could not fetch the instruments it plays its notes on, 135 MB from deb.debian.org")
    assert said.endswith("They are fetched once; ask again when joe can reach it.") and "\n" not in said


def test_instruments_named_are_played_on_and_none_is_fetched(tmp_path, monkeypatch):
    monkeypatch.setattr(Sound, "KEPT", tmp_path / "Instruments" / "FluidR3_GM.sf2")
    monkeypatch.setattr(Sound, "FONT_URL", (tmp_path / "gone.tar.gz").as_uri())
    (tmp_path / "mine.sf2").write_bytes(FONT)
    monkeypatch.setenv("JOE_INSTRUMENTS", str(tmp_path / "mine.sf2"))
    assert Sound.instruments() == tmp_path / "mine.sf2"
    monkeypatch.setenv("JOE_INSTRUMENTS", str(tmp_path / "not-there.sf2"))
    with pytest.raises(Sound.Unfetched, match="JOE_INSTRUMENTS names .*not-there.sf2, which is not a file"):
        Sound.instruments()
    assert not Sound.KEPT.parent.exists()


def test_what_joe_ships_names_the_soundfont_its_licence_lets_be_shared():
    assert Sound.FONT_URL.startswith("https://deb.debian.org/") and Sound.FONT_MEMBER.endswith("/FluidR3_GM.sf2")
    assert len(Sound.FONT_SUM) == 64
