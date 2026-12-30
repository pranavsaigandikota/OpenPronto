"""Private files are encrypted on the disk, old ones are taken over without loss, and a changed log is noticed."""
import json
import sqlite3
import sys

import pytest

from openpronto.chat import activity
from openpronto.safety import audit, sealed

pytestmark = pytest.mark.skipif(sys.platform != "win32" or not sealed.available(), reason="encryption needs Windows and sqlcipher3")
SECRET = "the diagnosis is hypertension"


def on_disk(folder) -> bytes:
    return b"".join(p.read_bytes() for p in folder.rglob("*") if p.is_file())


def old_database(path, wal=False):
    db = sqlite3.connect(path)
    if wal:
        db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE notes(id INTEGER PRIMARY KEY, text TEXT)")
    db.execute("CREATE VIRTUAL TABLE words USING fts5(text)")
    db.executemany("INSERT INTO notes(text) VALUES(?)", [(f"{SECRET} {i}",) for i in range(500)])
    db.execute("INSERT INTO words VALUES(?)", (SECRET,))
    db.execute("PRAGMA user_version=77")
    db.commit()
    return db


@pytest.mark.parametrize("wal", [False, True])
def test_an_old_database_is_encrypted_without_losing_a_row(tmp_path, wal):
    path = tmp_path / "library.db"
    old_database(path, wal).close()
    assert SECRET.encode() in on_disk(tmp_path)
    db = sealed.connect(path)
    assert db.execute("SELECT COUNT(*), MAX(text) FROM notes").fetchone() == (500, f"{SECRET} 99")
    assert db.execute("SELECT text FROM words WHERE words MATCH 'hypertension'").fetchall() == [(SECRET,)]
    assert db.execute("PRAGMA user_version").fetchone()[0] == 77
    db.close()
    assert SECRET.encode() not in on_disk(tmp_path) and b"SQLite format 3" not in path.read_bytes()
    with pytest.raises(sqlite3.DatabaseError):
        sqlite3.connect(path).execute("SELECT * FROM notes")


def test_words_in_a_running_database_never_reach_the_disk_in_plain_form(tmp_path):
    db = activity.open_db(tmp_path / "x.db", "PRAGMA journal_mode=WAL; CREATE TABLE IF NOT EXISTS t(a TEXT)")
    db.execute("INSERT INTO t VALUES(?)", (SECRET,))
    db.commit()
    assert SECRET.encode() not in on_disk(tmp_path)         # with the -wal file still there
    db.close()


def test_a_database_in_use_stays_as_it_is_and_is_encrypted_the_next_time(tmp_path):
    path = tmp_path / "memory.db"
    other = old_database(path, wal=True)
    db = sealed.connect(path, timeout=1)
    assert db.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 500
    db.close()
    other.close()
    sealed.connect(path).close()
    assert sealed.status(tmp_path)["memory.db"] is True


def test_a_copy_without_this_windows_account_opens_nothing_and_is_kept(tmp_path, monkeypatch):
    here, there = tmp_path / "here", tmp_path / "there"
    here.mkdir()
    old_database(here / "memory.db").close()
    sealed.connect(here / "memory.db").close()
    sealed.write_json(here / "open_chat.json", {"a": SECRET})
    there.mkdir()
    for p in here.iterdir():
        (there / p.name).write_bytes(p.read_bytes())

    ours, real = set(), sealed._dpapi

    def other_account(data, protect):
        if protect:
            ours.add(out := real(data, True))
            return out
        if data not in ours:
            raise OSError("not this account")
        return real(data, False)
    monkeypatch.setattr(sealed, "_dpapi", other_account)
    with pytest.raises(sealed.CantOpen):
        sealed.read_json(there / "open_chat.json")
    before = {p.read_bytes() for p in there.iterdir()}
    for _ in range(3):                                      # Pronto still starts, each time, and saves again
        db = activity.open_db(there / "memory.db", "CREATE TABLE IF NOT EXISTS t(a)")
        db.execute("INSERT INTO t VALUES(1)")
        db.commit()
        db.close()
    sealed.write_json(there / "open_chat.json", {"new": 1})
    assert before <= {p.read_bytes() for p in there.rglob("*") if p.is_file()}
    assert sealed.connect(there / "memory.db").execute("SELECT COUNT(*) FROM t").fetchone()[0] == 3


def test_when_windows_cannot_encrypt_at_all_nothing_is_moved(tmp_path, monkeypatch):
    old_database(tmp_path / "memory.db").close()
    sealed.connect(tmp_path / "memory.db").close()
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    sealed._keys.clear()

    def broken(_data, _protect):
        raise OSError("no service")
    monkeypatch.setattr(sealed, "_dpapi", broken)
    with pytest.raises(sealed.CantOpen):
        sealed.connect(tmp_path / "memory.db")
    activity.open_db(tmp_path / "memory.db", "CREATE TABLE IF NOT EXISTS t(a)").execute("SELECT * FROM t")
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


def test_a_lost_key_costs_no_file(tmp_path):
    old_database(tmp_path / "memory.db").close()
    sealed.connect(tmp_path / "memory.db").close()
    before = (tmp_path / "memory.db").read_bytes()
    (tmp_path / "data.key").unlink()
    sealed._keys.clear()
    sealed.connect(tmp_path / "memory.db").execute("CREATE TABLE t(a)")
    assert before in [p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()]


def test_a_changed_page_is_noticed(tmp_path):
    path = tmp_path / "memory.db"
    old_database(path).close()
    sealed.connect(path).close()
    raw = bytearray(path.read_bytes())
    for at in range(4096 + 50, len(raw), 4096):
        raw[at] ^= 1
    path.write_bytes(raw)
    db = sealed.connect(path)
    with pytest.raises(sealed.DatabaseError):
        db.execute("SELECT * FROM notes").fetchall()
    db.close()


def test_small_files_from_before_are_read_and_then_encrypted(tmp_path):
    f = tmp_path / "open_chat.json"
    f.write_text(json.dumps({"notes": [SECRET]}), encoding="utf-8")
    assert sealed.read_json(f) == {"notes": [SECRET]} and sealed.status(tmp_path) == {"open_chat.json": False}
    sealed.write_json(f, {"notes": [SECRET, "\u00e9\u4e2d"]})
    assert sealed.read_json(f)["notes"][1] == "\u00e9\u4e2d" and sealed.status(tmp_path) == {"open_chat.json": True}
    assert SECRET.encode() not in on_disk(tmp_path)


def test_an_export_opens_on_another_pc(tmp_path):
    path = tmp_path / "memory.db"
    old_database(path).close()
    sealed.connect(path).close()
    out = tmp_path / "out.db"
    out.write_bytes(sealed.plain_copy(path))
    assert sqlite3.connect(out).execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 500
    assert sorted(p.name for p in tmp_path.iterdir()) == ["data.key", "memory.db", "out.db"]


# ------------------------------------------------------------------ the log
@pytest.fixture
def book(tmp_path):
    path = tmp_path / "audit.jsonl"
    for i in range(5):
        audit.record("action", f"tool {i}", "yes by user", {"path": SECRET}, path)
    assert audit.verify(path) == (True, 5, "")
    return path


@pytest.mark.parametrize("attack", ["change", "remove", "swap", "cut", "cut all", "add", "no head", "garbage"])
def test_a_changed_log_is_noticed(book, attack):
    lines = book.read_text(encoding="utf-8").splitlines()
    if attack == "change":
        lines[1] = lines[1].replace("yes by user", "never asked")
    elif attack == "remove":
        del lines[2]
    elif attack == "swap":
        lines[1], lines[2] = lines[2], lines[1]
    elif attack == "cut":
        lines.pop()
    elif attack == "cut all":
        lines = []
    elif attack == "add":
        lines.append(lines[-1].replace('"n": 5', '"n": 6'))
    elif attack == "no head":
        book.with_suffix(".head").unlink()
    elif attack == "garbage":
        lines[3] = "[]"
    book.write_text("".join(x + "\n" for x in lines), encoding="utf-8", newline="\n")
    good, _, why = audit.verify(book)
    assert not good and why
    audit.record("action", "later", path=book)              # going on doesn't hide it
    assert not audit.verify(book)[0]


def test_the_log_holds_no_private_words(book):
    assert SECRET not in book.read_text(encoding="utf-8")


def test_every_step_reaches_the_log(tmp_path):
    from openpronto.safety.safety_gate import ReceiptStore, RiskTier

    store = ReceiptStore(tmp_path / "safety.db")
    store.log_run(turn_id="t", tool="delete_path", args={"path": SECRET}, risk_tier=list(RiskTier)[-1], decision="denied",
                  approved_by="user", status="blocked", verified=False, duration_ms=1, result_preview=SECRET)
    assert "delete_path" in (tmp_path / "audit.jsonl").read_text(encoding="utf-8") and SECRET.encode() not in on_disk(tmp_path)
    assert store.recent_runs()[0]["tool"] == "delete_path"


def test_locked_down_mode_never_falls_back_to_readable_files(monkeypatch, capsys):
    from openpronto import cli
    from openpronto.safety import modes

    monkeypatch.setattr(sealed, "cipher", None)
    monkeypatch.setattr(modes.ModeManager, "mode", modes.SetupMode.OPEN)
    assert sealed.must_not_start() == ""
    monkeypatch.setattr(modes.ModeManager, "mode", modes.SetupMode.REGULATED)
    monkeypatch.setattr(cli, "_start", lambda: None)
    assert "needs encryption" in sealed.must_not_start()
    assert cli.main(["security"]) != 0 and "needs encryption" in capsys.readouterr().err
