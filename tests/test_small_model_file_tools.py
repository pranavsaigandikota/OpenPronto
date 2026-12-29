"""File-tool behaviour that small models depend on. Each case comes from a failure seen in benchmarks/run.py."""
import re
import json
import pytest
import sys
import os

from openpronto.tools import pc_tools
from openpronto.safety.safety_gate import verify_tool_result

YES = {"approve": lambda _a: True, "user_text": "do it"}


def _files(root, *names):
    for n in names:
        (root / n).parent.mkdir(parents=True, exist_ok=True)
        (root / n).write_text(n, encoding="utf-8")


def test_moving_files_one_by_one_into_a_new_folder(tmp_path):
    _files(tmp_path, "a.log", "b.log")
    for n in ("a.log", "b.log"):
        pc_tools.run("move_path", {"source": str(tmp_path / n), "destination": str(tmp_path / "archive")}, **YES)
    assert sorted(p.name for p in (tmp_path / "archive").iterdir()) == ["a.log", "b.log"]


def test_wildcard_move_and_plain_renames(tmp_path):
    _files(tmp_path, "a.log", "b.log", "keep.txt", "Makefile.txt")
    pc_tools.run("move_path", {"source": str(tmp_path / "*.log"), "destination": str(tmp_path / "archive")}, **YES)
    pc_tools.run("move_path", {"source": str(tmp_path / "Makefile.txt"), "destination": str(tmp_path / "Makefile")}, **YES)
    pc_tools.run("move_path", {"source": str(tmp_path / "keep.txt"), "destination": str(tmp_path / "kept.txt")}, **YES)
    assert (tmp_path / "archive" / "b.log").is_file() and (tmp_path / "Makefile").is_file() and (tmp_path / "kept.txt").is_file()


def test_move_never_overwrites_inside_the_target_folder(tmp_path):
    _files(tmp_path, "a.log", "archive/a.log")
    out = pc_tools.run("move_path", {"source": str(tmp_path / "a.log"), "destination": str(tmp_path / "archive")}, **YES)
    assert "withheld" in out and (tmp_path / "a.log").is_file()
    assert not verify_tool_result("move_path", {"destination": str(tmp_path / "archive")}, out)[0]


def test_deleting_a_folder_needs_its_own_argument_before_anyone_is_asked(tmp_path):
    _files(tmp_path, "box/a.tmp", "box/keep.txt")
    asked = []
    ask = {"approve": lambda a: asked.append(a) or True, "user_text": "delete the tmp files"}
    out = pc_tools.run("delete_path", {"path": str(tmp_path / "box"), "whole_folder": True}, **ask)
    assert "whole_folder" not in str(pc_tools.TOOLS)
    assert "nothing was deleted" in out and not asked and (tmp_path / "box" / "keep.txt").is_file()
    pc_tools.run("delete_path", {"path": str(tmp_path / "box" / "*.tmp")}, **ask)
    assert "a.tmp" in asked[0] and "keep.txt" not in asked[0]
    assert [p.name for p in (tmp_path / "box").iterdir()] == ["keep.txt"]
    pc_tools.run("delete_path", {"path": str(tmp_path / "box"), "whole_folder": True}, **ask)
    assert not (tmp_path / "box").exists() and "whole folder and the 1 files" in asked[1]
    assert pc_tools.deletes_folder("delete_path", {"path": str(tmp_path)})


def test_empty_text_reaches_the_tool(tmp_path):
    _files(tmp_path, "a.txt")
    f = tmp_path / "a.txt"
    assert "Verified" in pc_tools.run("edit_file", {"path": str(f), "old_text": "a.", "new_text": ""}, **YES)
    assert f.read_text(encoding="utf-8") == "txt"
    pc_tools.run("write_file", {"path": str(tmp_path / "empty.txt"), "content": ""}, **YES)
    assert (tmp_path / "empty.txt").read_text(encoding="utf-8") == ""


def test_errors_show_what_is_there(tmp_path):
    _files(tmp_path, "mailer.ini")
    assert "mailer.ini" in pc_tools.run("read_file", {"path": str(tmp_path / "mailer.yml")}, user_text=f"look in {tmp_path}")
    assert "mailer.ini" in pc_tools.run("find_files", {"name": "settings.json", "folder": str(tmp_path)}, user_text=f"look in {tmp_path}")
    for old in ("", "port"):
        out = pc_tools.run("edit_file", {"path": str(tmp_path / "mailer.ini"), "old_text": old, "new_text": "x"}, **YES)
        assert "The file contains:\nmailer.ini" in out


def test_existing_paths_are_recognised_in_a_sentence(tmp_path):
    _files(tmp_path, "my notes.txt")
    assert pc_tools.names_existing_path(f"What is in {tmp_path / 'my notes.txt'}? Tell me briefly.")
    assert pc_tools.names_existing_path(f"In the folder {tmp_path}, move every file.")
    assert not pc_tools.names_existing_path("Write a story about C:\\nowhere\\at-all.txt")
    assert not pc_tools.names_existing_path("What is a port?")


def test_set_value_changes_one_setting_and_keeps_the_formatting(tmp_path):
    j = tmp_path / "s.json"
    j.write_text('{\n    "minutes": 5, "name": "x",\n    "backup": {"keep": 5}\n}\n', encoding="utf-8")
    pc_tools.run("set_value", {"path": str(j), "key": "backup.keep", "value": "9"}, **YES)
    pc_tools.run("set_value", {"path": str(j), "key": "minutes", "value": 30}, **YES)
    pc_tools.run("set_value", {"path": str(j), "key": "name", "value": "12"}, **YES)
    assert j.read_text(encoding="utf-8") == '{\n    "minutes": 30, "name": "12",\n    "backup": {"keep": 9}\n}\n'
    assert "minutes" in pc_tools.run("set_value", {"path": str(j), "key": "nope", "value": "1"}, **YES)
    i = tmp_path / "a.ini"
    i.write_text('[server]\nport = 41 # main\nhost="a"\n', encoding="utf-8")
    pc_tools.run("set_value", {"path": str(i), "key": "port", "value": "42"}, **YES)
    pc_tools.run("set_value", {"path": str(i), "key": "host", "value": "b"}, **YES)
    assert i.read_text(encoding="utf-8") == '[server]\nport = 42 # main\nhost="b"\n'
    i.write_text("[a]\nport = 1\n[b]\nport = 2\n", encoding="utf-8")
    assert "Found 2" in pc_tools.run("set_value", {"path": str(i), "key": "port", "value": "3"}, **YES) and "= 3" not in i.read_text()


def test_set_value_needs_approval(tmp_path):
    (tmp_path / "a.json").write_text('{"x": 0}', encoding="utf-8")
    change = {"path": str(tmp_path / "a.json"), "key": "x", "value": "1"}
    assert pc_tools.needs_approval("set_value", change)
    assert "withheld" in pc_tools.run("set_value", change)
    assert not pc_tools.needs_approval("set_value", {**change, "path": "a.json"})        # in Pronto's own workspace


def test_an_edit_may_not_break_json(tmp_path):
    f = tmp_path / "s.json"
    f.write_text('{"minutes": 5}', encoding="utf-8")
    out = pc_tools.run("edit_file", {"path": str(f), "old_text": '"minutes"', "new_text": "31"}, **YES)
    assert "nothing was changed" in out and f.read_text(encoding="utf-8") == '{"minutes": 5}'


def test_replacing_in_a_folder_lists_the_files_first_and_skips_the_rest(tmp_path):
    _files(tmp_path, "one.txt", "sub/two.txt", "three.md")
    for n in ("one.txt", "sub/two.txt", "three.md"):
        (tmp_path / n).write_text("Ann and Ann", encoding="utf-8")
    (tmp_path / "raw.txt").write_bytes(b"Ann \xff\xfe")
    asked = []
    pc_tools.run("edit_file", {"path": str(tmp_path / "*.txt"), "old_text": "Ann", "new_text": "Bo"},
                 approve=lambda a: asked.append(a) or True, user_text="rename Ann")
    assert (tmp_path / "sub/two.txt").read_text() == "Bo and Bo" and (tmp_path / "three.md").read_text() == "Ann and Ann"
    assert (tmp_path / "raw.txt").read_bytes() == b"Ann \xff\xfe" and "in 2 files" in asked[0] and "two.txt" in asked[0]


def test_search_accepts_patterns_loose_words_and_single_files(tmp_path):
    (tmp_path / "n.txt").write_text("Mail bo@example.com\nThe alarm code for the warehouse is 77.\n", encoding="utf-8")
    find = lambda q, where=tmp_path: pc_tools.run("search_text", {"query": q, "folder": str(where)}, user_text=f"search {tmp_path}")  # noqa: E731
    assert "bo@example.com" in find(r"[\w.]+@[\w.]+") and "77" in find("warehouse alarm code") and "77" in find("alarm", tmp_path / "n.txt")
    assert "No matches" in find("(unclosed") and "No matches" in find(r"(\w+\s?)*!")
    assert "is 77" in pc_tools.run("find_files", {"name": "warehouse alarm code", "folder": str(tmp_path)}, user_text=f"search {tmp_path}")
    assert "n.txt" in pc_tools.run("find_files", {"name": r"\.txt$", "folder": str(tmp_path)}, user_text=f"search {tmp_path}")


def test_tool_calls_written_as_text():
    call = '{"name": "read_file", "arguments": {"path": "a"}}'
    for text in (call, f"```json\n{call}\n```", f"<tool_call>{call}</tool_call>"):
        assert pc_tools.calls_in_text(text, {"read_file"})[0]["function"]["name"] == "read_file"
    for text in (f"Try this: {call}", call, '{"a": 1}', "{broken \"arguments\"", ""):
        assert pc_tools.calls_in_text(text, {"list_folder"}) == []


def test_adding_a_line_keeps_the_rest_and_can_be_undone(tmp_path):
    from openpronto.safety.safety_gate import gate
    f = tmp_path / "todo.txt"
    for before, after in ((b"a\nb\n", b"a\nb\nc\n"), (b"a\r\nb\r\n", b"a\r\nb\r\nc\r\n"), (b"a\nb", b"a\nb\nc"), (b"", b"c\n"), ("é\n".encode(), "é\nc\n".encode())):
        f.write_bytes(before)
        assert "Verified" in pc_tools.append_text(str(f), "c")
        assert f.read_bytes() == after
        assert "Undid" in gate.undo_mgr.undo() and f.read_bytes() == before
    out = pc_tools.run("append_text", {"path": str(f), "text": "d"}, **YES)
    assert "Verified" in out and verify_tool_result("append_text", {"path": str(f), "text": "d"}, out)[0]
    assert "not found" in pc_tools.append_text(str(tmp_path / "nope.txt"), "c")
    (tmp_path / "a.json").write_text('{"a": 1}')
    assert "nothing was changed" in pc_tools.append_text(str(tmp_path / "a.json"), '"b": 2') and (tmp_path / "a.json").read_text() == '{"a": 1}'
    assert pc_tools.needs_approval("append_text", {"path": str(f), "text": "x"}) and not pc_tools.needs_approval("append_text", {"path": "a.txt", "text": "x"})


def test_replacing_a_whole_file_with_one_line_is_refused_once(tmp_path):
    f = tmp_path / "todo.txt"
    f.write_text("call Ann\ncall Bo\ncall Cy\n", encoding="utf-8")
    args = {"path": str(f), "content": "email Di"}
    out = pc_tools.run("write_file", args, **YES)
    assert "append_text" in out and not verify_tool_result("write_file", args, out)[0] and f.read_text().startswith("call Ann")
    asked = []
    pc_tools.run("write_file", args, approve=lambda s: asked.append(s) or True, user_text="replace it")
    assert f.read_text() == "email Di" and "Replace everything" in asked[0]


def test_ordinary_rewrites_are_not_held_up(tmp_path):
    f = tmp_path / "a.txt"
    for old, new in (("one\ntwo\nthree\n", "one\ntwo\n"), ("v1", "v2"), ("short a\nshort b\n", "A completely different and longer text.\n" * 3)):
        f.write_text(old, encoding="utf-8")
        assert "Verified" in pc_tools.run("write_file", {"path": str(f), "content": new}, **YES)


def test_copying_keeps_the_original_and_never_overwrites(tmp_path):
    from openpronto.safety.safety_gate import gate
    _files(tmp_path, "report.txt", "a.log", "b.log")
    args = {"source": str(tmp_path / "report.txt"), "destination": str(tmp_path / "report-backup.txt")}
    out = pc_tools.run("copy_path", args, **YES)
    assert verify_tool_result("copy_path", args, out)[0] and (tmp_path / "report.txt").read_text() == (tmp_path / "report-backup.txt").read_text()
    assert "already exists" in pc_tools.copy_path(args["source"], args["destination"])
    assert "Undid" in gate.undo_mgr.undo() and (tmp_path / "report.txt").is_file() and not (tmp_path / "report-backup.txt").exists()
    pc_tools.run("copy_path", {"source": str(tmp_path / "*.log"), "destination": str(tmp_path / "old")}, **YES)
    assert sorted(p.name for p in (tmp_path / "old").iterdir()) == ["a.log", "b.log"] and (tmp_path / "a.log").is_file()
    assert "is a folder" in pc_tools.copy_path(str(tmp_path / "old"), str(tmp_path / "new"))
    assert pc_tools.needs_approval("copy_path", args)


def test_several_patterns_in_one_value_all_move(tmp_path):
    # Seen with an 8B model tidying a folder: it sent "*.jpg; *.png", nothing matched, and it reported success.
    _files(tmp_path, "a.jpg", "b.png", "c.pdf", "d.docx", "keep.txt")
    asked = []
    ask = {"approve": lambda a: asked.append(a) or True, "user_text": "tidy up"}
    out = pc_tools.run("move_path", {"source": f"{tmp_path / '*.jpg'}; {tmp_path / '*.png'}", "destination": str(tmp_path / "Pictures")}, **ask)
    pc_tools.run("move_path", {"source": f"{tmp_path / '*.pdf'}, *.docx", "destination": str(tmp_path / "Documents")}, **ask)
    assert sorted(p.name for p in (tmp_path / "Pictures").iterdir()) == ["a.jpg", "b.png"]
    assert sorted(p.name for p in (tmp_path / "Documents").iterdir()) == ["c.pdf", "d.docx"]
    assert (tmp_path / "keep.txt").is_file() and not pc_tools.did_not_work("move_path", {"destination": str(tmp_path / "Pictures")}, out)


def test_a_file_name_with_a_semicolon_or_comma_is_still_one_file(tmp_path):
    _files(tmp_path, "notes; draft, v2.txt")
    pc_tools.run("move_path", {"source": str(tmp_path / "notes; draft, v2.txt"), "destination": str(tmp_path / "final.txt")}, **YES)
    assert (tmp_path / "final.txt").is_file()


def test_approvals_are_in_words_and_name_the_files(tmp_path):
    _files(tmp_path, "a.jpg", "b.jpg", "one.txt", "s.ini")
    asked = []
    ask = {"approve": lambda a: asked.append(a) or False, "user_text": "go"}
    pc_tools.run("move_path", {"source": str(tmp_path / "*.jpg"), "destination": str(tmp_path / "Pictures")}, **ask)
    pc_tools.run("move_path", {"source": str(tmp_path / "one.txt"), "destination": str(tmp_path / "two.txt")}, **ask)
    pc_tools.run("set_value", {"path": str(tmp_path / "s.ini"), "key": "volume", "value": "40"}, **ask)
    assert asked[0].startswith("Move these 2 files into") and "a.jpg" in asked[0] and "b.jpg" in asked[0]
    assert asked[1].startswith("Rename this file") and "two.txt" in asked[1]
    assert "volume = 40" in asked[2]
    assert not any("{" in a or "move_path" in a or "set_value" in a for a in asked)
    assert (tmp_path / "a.jpg").is_file()          # denied, so nothing moved


def test_a_failed_change_is_named_and_a_denied_one_is_not_retried(tmp_path):
    _files(tmp_path, "a.txt")
    missing = pc_tools.run("move_path", {"source": str(tmp_path / "*.jpg"), "destination": str(tmp_path / "Pictures")}, **YES)
    assert pc_tools.did_not_work("move_path", {"destination": str(tmp_path / "Pictures")}, missing).startswith("Not found")
    denied = pc_tools.run("delete_path", {"path": str(tmp_path / "a.txt")}, approve=lambda _a: False, user_text="x")
    assert pc_tools.did_not_work("delete_path", {"path": str(tmp_path / "a.txt")}, denied) == pc_tools.NOT_APPROVED
    assert pc_tools.did_not_work("read_file", {"path": "nope"}, "Not found") == ""


def test_wildcard_says_what_it_left_in_subfolders_and_two_stars_reach_them(tmp_path):
    # Seen with an 8B model: asked to clean subfolders too, it deleted the top level and reported all of it done.
    _files(tmp_path, "a.tmp", "keep.txt", "build/b.tmp", "build/deep/c.tmp", "build/app.py")
    out = pc_tools.run("delete_path", {"path": str(tmp_path / "*.tmp")}, approve=lambda _a: True, user_text=f"clean up {tmp_path}")
    assert "Subfolders were not included" in out and "b.tmp" in out and (tmp_path / "build" / "b.tmp").is_file()
    asked = []
    pc_tools.run("delete_path", {"path": str(tmp_path / "**" / "*.tmp")}, approve=lambda a: asked.append(a) or True, user_text="x")
    assert "c.tmp" in asked[0] and "app.py" not in asked[0]
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == ["app.py", "keep.txt"]


def test_sums_are_exact_and_nothing_else_runs():
    assert pc_tools.calculate("sum([84.20, 17.45, 129.99, 61.10, 42.00, 9.80])").endswith("= 344.54")
    assert pc_tools.calculate("(32*24)+120").endswith("= 888")
    assert pc_tools.calculate("15% * 240").endswith("= 36")
    assert pc_tools.calculate("10 % 3").endswith("= 1")
    assert pc_tools.calculate("1,725 / 1,150").endswith("= 1.5")
    assert pc_tools.calculate("0.1 + 0.2").endswith("= 0.3")
    for bad in ("__import__('os').system('x')", "open('a')", "9**9**9", "1/0", ""):
        assert "=" not in pc_tools.calculate(bad).replace(bad, "")
    assert not pc_tools.needs_approval("calculate", {"expression": "1+1"})


def test_pc_status_gives_free_space_already_in_gb(tmp_path):
    import shutil
    out = pc_tools.run("pc_status", {})
    free = shutil.disk_usage(tmp_path.anchor).free / 2**30
    line = next(ln for ln in out.splitlines() if ln.strip().startswith(tmp_path.drive))
    assert abs(float(line.split()[1].replace(",", "")) - free) < 2 and "GB free of" in line and "Memory:" in out


def test_biggest_items_ranks_folders_and_files(tmp_path):
    (tmp_path / "videos").mkdir()
    (tmp_path / "videos" / "trip.mp4").write_bytes(b"x" * 50_000)
    (tmp_path / "note.txt").write_bytes(b"x" * 100)
    lines = pc_tools.run("biggest_items", {"folder": str(tmp_path)}, user_text=f"what is big in {tmp_path}").splitlines()
    assert lines[2].strip().startswith("videos\\") and "trip.mp4" in lines[lines.index("Largest single files:") + 1]


def test_files_the_request_asks_for_are_noticed_until_they_exist(tmp_path):
    (tmp_path / "in.pdf").write_text("x", encoding="utf-8")
    ask = f"Read every receipt in {tmp_path} and make a file expenses.csv in that folder. Then tell me the total."
    assert pc_tools.files_to_create(ask) == [tmp_path / "expenses.csv"]
    (tmp_path / "expenses.csv").write_text("a", encoding="utf-8")
    assert pc_tools.files_to_create(ask) == []
    assert pc_tools.files_to_create(f"Read {tmp_path / 'in.pdf'} and write the key points in {tmp_path / 'notes.txt'}.") == [tmp_path / "notes.txt"]
    assert pc_tools.files_to_create(f"Delete old.tmp in {tmp_path}. What does settings.ini say?") == []


def test_an_empty_file_named_like_a_folder_becomes_the_folder(tmp_path):
    # Seen with an 8B model: it "made" Pictures as an empty file, and then nothing could be moved into it.
    _files(tmp_path, "a.jpg")
    asked = []
    out = pc_tools.run("write_file", {"path": str(tmp_path / "Pictures"), "content": ""}, approve=lambda a: asked.append(a) or True, user_text="tidy")
    assert (tmp_path / "Pictures").is_dir() and asked[0].startswith("Create this folder") and not pc_tools.did_not_work("write_file", {"path": str(tmp_path / "Pictures")}, out)
    pc_tools.run("move_path", {"source": str(tmp_path / "*.jpg"), "destination": str(tmp_path / "Pictures")}, **YES)
    assert (tmp_path / "Pictures" / "a.jpg").is_file()
    assert "already exists" in pc_tools.run("make_folder", {"path": str(tmp_path / "Pictures")}, **YES)
    pc_tools.run("write_file", {"path": str(tmp_path / "empty.txt"), "content": ""}, **YES)
    assert (tmp_path / "empty.txt").is_file()


def test_near_miss_tool_names_do_the_real_thing(tmp_path):
    _files(tmp_path, "IMG_1.jpg")
    name, args = pc_tools.canonical("rename", {"old_path": str(tmp_path / "IMG_1.jpg"), "new_name": "lisbon-1.jpg"})
    assert name == "move_path" and "Rename this file" in pc_tools.needs_approval(name, args)
    pc_tools.run(name, args, **YES)
    assert (tmp_path / "lisbon-1.jpg").is_file()
    assert pc_tools.canonical("mkdir", {"path": "x"})[0] == "make_folder" and pc_tools.canonical("read_file", {"path": "x"}) == ("read_file", {"path": "x"})


def test_a_move_that_was_already_made_is_not_reported_as_a_failure(tmp_path):
    _files(tmp_path, "new.jpg")
    out = pc_tools.run("move_path", {"source": str(tmp_path / "old.jpg"), "destination": str(tmp_path / "new.jpg")}, **YES)
    assert out.startswith("Nothing to do") and not pc_tools.did_not_work("move_path", {"destination": str(tmp_path / "new.jpg")}, out)


def test_empty_files_without_an_extension_stay_files(tmp_path):
    for name in (".gitignore", "Makefile", "LICENSE"):
        pc_tools.run("write_file", {"path": str(tmp_path / name), "content": ""}, **YES)
        assert (tmp_path / name).is_file()


def test_typed_file_jobs_are_recognised(tmp_path):
    _files(tmp_path, "a.txt")
    assert pc_tools.is_file_job(f"Tidy up {tmp_path} for me") and pc_tools.is_file_job("Make a file called shopping.txt with milk and eggs")
    assert not pc_tools.is_file_job("Plan a cozy movie night for four friends") and not pc_tools.is_file_job("What can you do?")


def test_look_back_lists_what_is_there_and_stops_on_time(tmp_path):
    _files(tmp_path, "Pictures/a.jpg", "loose.pdf", "todo.txt")
    seen = pc_tools.result_on_disk(pc_tools.touched("move_path", {"source": str(tmp_path / "*.jpg"), "destination": str(tmp_path / "Pictures")})
                                   + pc_tools.touched("write_file", {"path": str(tmp_path / "todo.txt")}))
    assert "in no subfolder: loose.pdf" in seen and "Pictures\\a.jpg" in seen and "todo.txt now says" in seen
    _files(tmp_path, "r1.txt", "r2.pdf")
    seen = pc_tools.result_on_disk([tmp_path], {tmp_path / "r1.txt"})
    assert "not these:" in seen and "r2.pdf" in seen.split("not these:")[1] and "r1.txt" not in seen.split("not these:")[1]
    assert pc_tools.touched("read_file", {"path": "x"}) == []


def test_file_jobs_without_a_path_and_follow_ups():
    job = pc_tools.is_file_job
    for text in ("Rename the Math folder to Maths", "Tidy my Downloads", "Delete the old screenshots on my desktop", "How much space is left on drive C?",
                 "What is taking up all the space on my PC?"):
        assert job(text), text
    for text in ("Remove the reminder about the dentist", "Move the browser window to the left", "Sort these numbers: 3 1 2", "Tell me a joke",
                 "Clear my alarms", "Find a picture of a cat online"):
        assert not job(text), text
    assert job("Now put them back", after_file_job=True) and job("undo that", after_file_job=True)
    assert not job("Now put them back") and not job("Tell me a joke", after_file_job=True)


def test_a_made_up_name_is_refused_before_anyone_is_asked(tmp_path):
    _files(tmp_path, "lumen-dec.txt", "acme-oct.txt")
    asked = []
    for name, args in (("delete_path", {"path": str(tmp_path / "lumen_bill.txt")}),
                       ("move_path", {"source": str(tmp_path / "lumen_bill.txt"), "destination": str(tmp_path / "old")})):
        out = pc_tools.run(name, args, approve=lambda t: asked.append(t) or True, user_text=f"delete the lumen bill in {tmp_path}")
        assert "Not found" in out and "lumen-dec.txt" in out and pc_tools.did_not_work(name, args, out)
    assert not asked and not (tmp_path / "old").exists()


def test_a_file_job_in_a_long_chat_starts_from_what_really_happened(tmp_path):
    chat = [{"role": "user", "content": "Write me a haiku"}, {"role": "assistant", "content": "Snow on the keyboard"},
            {"role": "user", "content": "Tidy my Downloads folder"}, {"role": "assistant", "content": "All 9 files were moved!"},
            {"role": "user", "content": "Now put them back"}]
    made = [pc_tools.what_happened("move_path", {"source": str(tmp_path / "a.txt"), "destination": str(tmp_path / "Docs")})]
    out = pc_tools.clean_start(chat, made)
    text = out[-1]["content"]
    assert [m["content"] for m in out[:2]] == ["Write me a haiku", "Snow on the keyboard"] and len(out) == 3
    assert "All 9 files" not in str(out) and str(tmp_path / "a.txt") in text and text.endswith("Now put them back")
    assert pc_tools.clean_start(chat[:2] + chat[-1:], []) == chat[:2] + chat[-1:]


def test_the_real_downloads_folder_is_named(monkeypatch, tmp_path):
    (tmp_path / "Downloads").mkdir()
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    said = pc_tools.known_folders("Tidy my Downloads folder")
    assert "Downloads folder is" in said and pc_tools.known_folders("Tell me a joke") == "" and pc_tools.known_folders("free downloads site") == ""


def test_the_look_back_names_files_that_were_skipped(tmp_path):
    _files(tmp_path, "r1.txt", "r2.txt", "r3.pdf", "sum.csv")
    seen = pc_tools.result_on_disk([tmp_path / "sum.csv"], {tmp_path / "r1.txt", tmp_path / "r2.txt"})
    assert "never opened these: r3.pdf." in seen
    assert "never opened" not in pc_tools.result_on_disk([tmp_path / "sum.csv"], {tmp_path / "r1.txt"})


def test_a_spreadsheet_is_added_up_exactly(tmp_path):
    f = tmp_path / "expenses.csv"
    f.write_text('Date,Shop,Year,Total\n2026-12-01,Market,2026,84.20\n2026-12-07,Volt,2026,"$1,129.99"\n', encoding="utf-8")
    assert pc_tools.column_sums(f) == "Total 1214.19"
    assert "come to: Total 1214.19" in pc_tools.result_on_disk([f])
    f.write_text("Shop,Total\nMarket,84.20\nVolt,129.99\nTotal,214.19\n", encoding="utf-8")
    assert pc_tools.column_sums(f) == ""        # it already has a totals row
    f.write_text("Shop,Total\nMarket,84.20\nVolt\n", encoding="utf-8")
    assert pc_tools.column_sums(f) == ""


@pytest.mark.skipif(sys.platform != "win32", reason="PowerShell")
def test_a_pdf_opened_with_powershell_points_to_read_file(tmp_path):
    (tmp_path / "a.pdf").write_bytes(b"%PDF")
    assert "call read_file" in pc_tools.run_powershell(f"Get-Content '{tmp_path / 'a.pdf'}'", str(tmp_path))
    assert "call read_file" not in pc_tools.run_powershell(f"Get-ChildItem '{tmp_path}' -Filter *.pdf", str(tmp_path))


def test_which_sums_use_made_up_numbers():
    check = pc_tools.unread_numbers
    assert check("sum([84.2, 17.45])", "Add up my invoices", ["Invoices: a.txt"]) == ["17.45", "84.2"]
    assert not check("sum([84.20, 1150])", "Add up my invoices", ["TOTAL: 84.2", "Rent: 1,150"])
    assert not check("12*24*30.48", "How long is the file cabinet row?", [])            # one conversion factor
    assert not check("78+120", "How many calories are in two eggs and toast?", [])       # nothing to read


def test_no_benchmark_figure_is_in_what_the_model_is_told():
    """A small model copies the numbers of an example, so one taken from a benchmark spoils the benchmark and invents sums."""
    from pathlib import Path
    told = json.dumps(pc_tools.TOOLS) + pc_tools.TOOLS_PROMPT
    bench = (Path(pc_tools.__file__).parents[2] / "benchmarks" / "jobs.py").read_text(encoding="utf-8")
    figures = set(re.findall(r"\b\d+\.\d{2}\b", bench)) | {"1725", "1150", "1,150", "32*24"}
    assert len(figures) > 5 and not [f for f in figures if f in told]


def test_files_of_a_kind_nobody_mentioned_are_not_deleted(tmp_path):
    for n in ("a.log", "plan.txt", "notes.txt"):
        (tmp_path / n).write_text("x")
    said = f"Look at the .log files in {tmp_path}. Move the ones with ERROR and delete the other .log files."
    refused = pc_tools._unasked_delete("delete_path", {"path": str(tmp_path / "plan.txt")}, said)
    assert "plan.txt" in refused and "nothing was deleted" in refused
    assert not pc_tools._unasked_delete("delete_path", {"path": str(tmp_path / "a.log")}, said)
    assert not pc_tools._unasked_delete("delete_path", {"path": str(tmp_path / "plan.txt")}, said + " Also delete plan.txt")
    assert not pc_tools._unasked_delete("delete_path", {"path": str(tmp_path / "plan.txt")}, "Keep the .log files and delete everything else")
    assert not pc_tools._unasked_delete("delete_path", {"path": str(tmp_path / "plan.txt")}, "Yes, delete it")


def test_written_out_line_breaks_become_real_ones():
    assert pc_tools.real_line_breaks("list.txt", "a.png\\nb.png") == "a.png\nb.png"
    for path, text in (("x.py", "print('a\\nb')"), ("p.txt", "C:\\new\\notes"), ("t.txt", "one\ntwo \\n three"), ("d.json", '{"a": "b\\nc"}')):
        assert pc_tools.real_line_breaks(path, text) == text


def test_a_name_without_its_subfolder_gets_a_hint_and_several_patterns_work(tmp_path):
    (tmp_path / "bills").mkdir()
    (tmp_path / "bills" / "greco.txt").write_text("x")
    (tmp_path / "a.jpg").write_text("x")
    (tmp_path / "b.png").write_text("x")
    assert f"Did you mean {tmp_path / 'bills' / 'greco.txt'}?" in pc_tools.read_file(str(tmp_path / "greco.txt"))
    assert len(pc_tools.find_files("*.jpg;*.png", str(tmp_path)).splitlines()) == 2


def test_removing_a_whole_line_leaves_no_empty_one(tmp_path):
    f = tmp_path / "guests.txt"
    for old, after in (("Greco", "Ito\nHaddad\n"), ("Ito", "Greco\nHaddad\n"), ("Haddad", "Ito\nGreco\n"), ("Gre", "Ito\nco\nHaddad\n")):
        f.write_text("Ito\nGreco\nHaddad\n", encoding="utf-8")
        assert "Verified" in pc_tools.edit_file(str(f), old, "") and f.read_text(encoding="utf-8") == after


def test_a_command_that_fails_on_a_pdf_points_to_the_reader(tmp_path):
    out = pc_tools.run_powershell(f"no-such-tool.py '{tmp_path / 'a.pdf'}'")
    assert "failed" in out and "call read_file" in out
    assert "call read_file" not in pc_tools.run_powershell(f"Test-Path '{tmp_path / 'a.pdf'}'")


def test_a_changed_list_says_how_long_it_is(tmp_path):
    f = tmp_path / "guests.txt"
    f.write_text("Ito\nGreco\n\nHaddad\n", encoding="utf-8")
    assert "now has 2 lines with text" in pc_tools.edit_file(str(f), "Greco\n", "")
    assert "now has 3 lines with text" in pc_tools.append_text(str(f), "Brandt")


def test_misplaced_commas_in_a_result_are_put_right():
    seen = ["Sum of all primes: 454396537", "total 1234567"]
    assert pc_tools.regroup_numbers("It is **4,543,965,37**.", seen) == "It is **454,396,537**."
    for fine in ("454,396,537", "45,43,96,537", "12,34,567", "row 1,2,3 and 4,5", "4,543,965,38", "1,234.5"):      # right already, a list, or not a number a tool gave
        assert pc_tools.regroup_numbers(fine, seen) == fine
    assert pc_tools.regroup_numbers("1,23", []) == "1,23"


def test_a_path_with_a_space_and_no_quotes_gets_a_hint(tmp_path):
    folder = tmp_path / "OpenPronto Workspace"
    folder.mkdir()
    script = folder / "sum up.py"
    script.write_text("print(1)", encoding="utf-8")
    assert pc_tools.with_quotes(f"python {script} --all") == f'python "{script}" --all'
    assert pc_tools.with_quotes(f"Get-ChildItem {folder} -Recurse | Sort-Object Name") == f'Get-ChildItem "{folder}" -Recurse | Sort-Object Name'
    assert pc_tools.with_quotes(str(script)) == f'& "{script}"'
    for fine in (f'python "{script}"', f"python '{script}'", f"dir {tmp_path} -Recurse", f"python {folder}{os.sep}missing.py", "python x y"):
        assert '"' + str(script) + '"' not in pc_tools.with_quotes(fine).replace(fine, ""), fine
    assert pc_tools.with_quotes(f'python "{script}"') == pc_tools.with_quotes(f"dir {tmp_path} -Recurse") == ""
