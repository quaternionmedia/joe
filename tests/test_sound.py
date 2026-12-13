"""The instruments joe plays its notes on: fetched once, checked by their sum,
and kept; or what went wrong and what to do, when they cannot be."""

import hashlib
import io
import os
import tarfile
import time

import pytest

from Modules import Sound

FONT = b"RIFF\x00\x00\x00\x00sfbk: a soundfont, as far as these tests go"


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

    at(tmp_path / "nowhere.tar.gz", sum="0" * 64)  # nothing is fetched from the real place, whatever a test forgets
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
    with pytest.raises(Sound.Unfetched, match="what came is not them, so none of it was kept.*SHA-256"):
        Sound.instruments()
    assert list(Sound.KEPT.parent.iterdir()) == []


def test_an_archive_without_the_soundfont_is_not_kept(tmp_path, fetched_from):
    fetched_from(archive(tmp_path / "font.tar.gz", member="something else"))
    with pytest.raises(Sound.Unfetched, match="what came is not them"):
        Sound.instruments()
    assert list(Sound.KEPT.parent.iterdir()) == []


def test_instruments_that_cannot_be_reached_say_to_go_online_and_ask_again(tmp_path, fetched_from):
    with pytest.raises(Sound.Unfetched) as raised:
        Sound.instruments()
    said = str(raised.value)
    assert said.startswith("joe could not download the instruments it plays its notes on (135 MB, once). "
                           "See that this computer is online, then have joe listen again. (Asked of ")
    assert "\n" not in said  # a run's last line is what is said of its piece
    assert list(Sound.KEPT.parent.iterdir()) == []


def test_instruments_that_cannot_be_saved_say_where_and_how_much_room_they_take(tmp_path, fetched_from):
    fetched_from(archive(tmp_path / "font.tar.gz"))
    Sound.KEPT.parent.write_text("a file where the folder would be")
    with pytest.raises(Sound.Unfetched) as raised:
        Sound.instruments()
    said = str(raised.value)
    assert said.startswith(f"joe could not save the instruments it plays its notes on in {Sound.KEPT.parent} (")
    assert said.endswith("They take 300 MB of room there while they download; have joe listen again once they can "
                         "be saved.") and "\n" not in said


def test_what_a_fetch_that_was_stopped_left_is_cleared_by_a_later_one(tmp_path, fetched_from):
    fetched_from(archive(tmp_path / "font.tar.gz"))
    Sound.KEPT.parent.mkdir()
    stopped, live = Sound.KEPT.with_name(".FluidR3_GM.sf2.1.tar.gz"), Sound.KEPT.with_name(".FluidR3_GM.sf2.2")
    for one in (stopped, live):
        one.write_bytes(b"half of it")
    long_ago = time.time() - 2 * Sound.STRAY
    os.utime(stopped, (long_ago, long_ago))
    Sound.instruments()
    assert sorted(one.name for one in Sound.KEPT.parent.iterdir()) == [live.name, "FluidR3_GM.sf2"]


def test_a_kept_file_that_is_no_soundfont_is_fetched_again(tmp_path, fetched_from):
    fetched_from(archive(tmp_path / "font.tar.gz"))
    Sound.KEPT.parent.mkdir()
    Sound.KEPT.write_bytes(b"not one")
    told = []
    assert Sound.instruments(told.append).read_bytes() == FONT and told == ["instruments"]


def test_instruments_named_are_played_on_and_none_is_fetched(tmp_path, monkeypatch):
    monkeypatch.setattr(Sound, "KEPT", tmp_path / "Instruments" / "FluidR3_GM.sf2")
    monkeypatch.setattr(Sound, "FONT_URL", (tmp_path / "gone.tar.gz").as_uri())
    (tmp_path / "mine.sf2").write_bytes(FONT)
    monkeypatch.setenv("JOE_INSTRUMENTS", str(tmp_path / "mine.sf2"))
    assert Sound.instruments() == tmp_path / "mine.sf2"
    (tmp_path / "words.sf2").write_text("no soundfont")
    for other in ("not-there.sf2", "words.sf2"):
        monkeypatch.setenv("JOE_INSTRUMENTS", str(tmp_path / other))
        with pytest.raises(Sound.Unfetched, match=f"JOE_INSTRUMENTS names .*{other}, which is not a soundfont"):
            Sound.instruments()
    assert not Sound.KEPT.parent.exists()


def test_what_joe_ships_names_the_soundfont_its_licence_lets_be_shared():
    assert Sound.FONT_URL.startswith("https://deb.debian.org/") and Sound.FONT_MEMBER.endswith("/FluidR3_GM.sf2")
    assert len(Sound.FONT_SUM) == 64
