"""The coding tasks of ``coding.py``: what is asked, the files that are there, and a check that the agent never sees.

The Coder was improved while watching the "practice" tasks, so only the "held out" ones say how it does on new work.
A check is a program that runs in the sandbox next to the finished files; ``ANSWER:a|b`` means the reply has to name a and b.
"""
from __future__ import annotations

from typing import NamedTuple


class Task(NamedTuple):
    group: str
    request: str
    files: dict[str, str]
    check: str
    language: str = "python"


TASKS = {
    "bugs": Task(
        "practice",
        "Some tests in tests/test_cart.py fail. Find out why and fix the code.",
        {
            "shop/__init__.py": "",
            "shop/prices.py": '''def subtotal(items):
    """items: list of (name, unit price, quantity)"""
    return sum(price * qty for _name, price, qty in items)


def discount(amount, qty):
    """10% off when ten or more pieces are bought."""
    if qty > 10:
        return amount * 0.9
    return amount
''',
            "shop/cart.py": '''from shop.prices import discount, subtotal


class Cart:
    def __init__(self, items=[]):
        self.items = items

    def add(self, name, price, qty=1):
        self.items.append((name, price, qty))

    def total(self):
        qty = sum(i[2] for i in self.items)
        return round(discount(subtotal(self.items), qty), 2)
''',
            "tests/test_cart.py": '''import unittest
from shop.cart import Cart


class CartTest(unittest.TestCase):
    def test_total(self):
        c = Cart()
        c.add("pen", 2.0, 3)
        self.assertEqual(c.total(), 6.0)

    def test_new_cart_is_empty(self):
        self.assertEqual(Cart().total(), 0)

    def test_ten_pieces_get_the_discount(self):
        c = Cart()
        c.add("pen", 1.0, 10)
        self.assertEqual(c.total(), 9.0)


if __name__ == "__main__":
    unittest.main()
''',
        },
        '''import sys,subprocess; sys.path.insert(0,".")
from shop.cart import Cart
a=Cart(); a.add("x",5,1); b=Cart(); assert b.total()==0; b.add("y",1,10); assert b.total()==9.0; assert a.total()==5
c=Cart(); c.add("y",1,9); assert c.total()==9; c=Cart([("z",2,2)]); assert c.total()==4
''',
    ),
    "feature": Task(
        "practice",
        "Add two commands to notes.py: 'search WORD' prints the notes that contain the word (any upper or lower case) with their original numbers, and 'delete N' deletes note number N and prints 'Deleted note N'. If there is no note N, print 'No note N' and exit with code 1.",
        {
            "notes.py": '''"""Notes on the command line: python notes.py add TEXT | list"""
import json
import sys
from pathlib import Path

STORE = Path("notes.json")


def load():
    return json.loads(STORE.read_text()) if STORE.exists() else []


def save(notes):
    STORE.write_text(json.dumps(notes))


def add(text):
    notes = load()
    notes.append({"text": text})
    save(notes)
    print(f"Added note {len(notes)}")


def show():
    for i, n in enumerate(load(), 1):
        print(f"{i}. {n['text']}")


def main(argv):
    if len(argv) >= 2 and argv[0] == "add":
        add(" ".join(argv[1:]))
    elif argv == ["list"]:
        show()
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
''',
            "test_notes.py": '''import os
import tempfile
import unittest

import notes


class NotesTest(unittest.TestCase):
    def setUp(self):
        self.old = os.getcwd()
        self.dir = tempfile.TemporaryDirectory()
        os.chdir(self.dir.name)

    def tearDown(self):
        os.chdir(self.old)
        self.dir.cleanup()

    def test_add(self):
        self.assertEqual(notes.main(["add", "milk"]), 0)
        self.assertEqual(notes.load(), [{"text": "milk"}])
''',
        },
        '''import subprocess,sys
def r(*a):
    p=subprocess.run([sys.executable,"notes.py",*a],capture_output=True,text=True); return p.returncode,p.stdout.strip()
r("add","Buy milk"); r("add","Call Ana"); r("add","milk the cow")
c,o=r("search","MILK"); assert c==0 and "1. Buy milk" in o and "3. milk the cow" in o and "Ana" not in o,o
assert r("delete","2")==(0,"Deleted note 2"); c,o=r("list"); assert o.splitlines()==["1. Buy milk","2. milk the cow"],o
assert r("delete","9")==(1,"No note 9"); assert r("delete","0")==(1,"No note 0"),r("delete","0"); assert len(r("list")[1].splitlines())==2
''',
    ),
    "todo": Task(
        "practice",
        "Build a to-do app for the command line in todo.py. 'python todo.py add TEXT' adds a task, 'python todo.py list' prints one line per task like '1. [ ] TEXT' or '1. [x] TEXT' when it is done, 'python todo.py done N' marks task N as done, 'python todo.py remove N' removes it. Tasks are kept in tasks.json in the current folder. A wrong number prints an error message and exits with code 1.",
        {
        },
        '''import subprocess,sys,os
def r(*a):
    p=subprocess.run([sys.executable,"todo.py",*a],capture_output=True,text=True); return p.returncode,p.stdout.strip(),p.stderr
if os.path.exists("tasks.json"): os.remove("tasks.json")
assert r("list")[0]==0; assert r("add","buy","milk")[0]==0 or r("add","buy milk")[0]==0
if "buy milk" not in r("list")[1]:
    if os.path.exists("tasks.json"): os.remove("tasks.json")
    r("add","buy milk")
r("add","call Ana"); assert r("list")[1].splitlines()==["1. [ ] buy milk","2. [ ] call Ana"],r("list")
assert r("done","1")[0]==0; assert r("list")[1].splitlines()[0]=="1. [x] buy milk"; c=r("done","7"); assert c[0]==1 and (c[1] or c[2]) and "Traceback" not in c[2],c
assert r("remove","1")[0]==0; assert r("list")[1].splitlines()==["1. [ ] call Ana"]; assert r("remove","0")[0]==1; assert os.path.exists("tasks.json")
''',
    ),
    "rename": Task(
        "practice",
        "Rename the function calc to total_price everywhere in this project, and give it an optional parameter tax=0.0 that adds the tax rate (0.2 means 20 percent on top).",
        {
            "billing/__init__.py": '''from .core import calc
''',
            "billing/core.py": '''def calc(lines):
    return sum(p * q for p, q in lines)
''',
            "billing/report.py": '''from .core import calc


def report(lines):
    return f"Total: {calc(lines):.2f}"
''',
            "main.py": '''import billing
from billing.report import report

LINES = [(2.5, 4), (10, 1)]

if __name__ == "__main__":
    print(report(LINES))
    print(billing.calc(LINES))
''',
            "README.md": '''# Billing

Use `billing.calc(lines)` to get a total.
''',
        },
        '''import sys,subprocess,pathlib,re; sys.path.insert(0,".")
import billing; from billing.report import report
assert billing.total_price([(2,3)])==6 and abs(billing.total_price([(10,1)],tax=0.2)-12)<1e-9 and report([(2,3)])=="Total: 6.00"
for p in pathlib.Path(".").rglob("*.py"):
    if p.name!="hidden_check.py": assert not re.search(r"\\bcalc\\b",p.read_text(encoding="utf-8")),p
assert not re.search(r"\\bcalc\\b",open("README.md",encoding="utf-8").read()); assert subprocess.run([sys.executable,"main.py"],capture_output=True,text=True).stdout.split()[-1].startswith("20")
''',
    ),
    "question": Task(
        "practice",
        "Where is the tax rate set, and which function uses it?",
        {
            "app/config.py": '''CURRENCY = 'EUR'
VAT = 0.21
''',
            "app/invoice.py": '''from app.config import VAT


def net(lines):
    return sum(lines)


def gross(lines):
    return net(lines) * (1 + VAT)
''',
            "app/mail.py": '''def send(to, text):
    print(to, text)
''',
        },
        "ANSWER:config.py|gross",
    ),
    "page": Task(
        "practice",
        "Build a tip calculator web page: index.html with fields for the bill, the tip in percent and the number of people, and calc.js with the function splitBill(bill, tipPercent, people) that returns an object with total and perPerson, both rounded to 2 decimals. It throws an Error when people is less than 1 or the bill is negative. The page shows the result while typing. calc.js must work in the browser with a normal script tag and also with require in Node.",
        {
        },
        '''const m=require("./calc.js"); const a=require("assert"); const f=m.splitBill||m;
a.deepStrictEqual({...f(50,20,2)},{total:60,perPerson:30}); a.strictEqual(f(10,0,3).perPerson,3.33); a.throws(()=>f(10,10,0)); a.throws(()=>f(-1,10,1));
const h=require("fs").readFileSync("index.html","utf8"); a.ok(/calc\\.js/.test(h)&&(h.match(/<input/g)||[]).length>=3); a.ok(!/require\\(/.test(h));
''',
        "javascript",
    ),
    "deep": Task(
        "practice",
        "Users report that report.py shows the wrong month total when two customers are printed after each other. Find the cause and fix it. Add a test for it.",
        {
            "cache.py": '''_store = {}


def cached(fn):
    def inner(*args, **kwargs):
        key = (fn.__name__, args[1:])
        if key not in _store:
            _store[key] = fn(*args, **kwargs)
        return _store[key]
    return inner
''',
            "orders.py": '''from cache import cached

ORDERS = [
    ("ana", "2026-01", 10),
    ("ana", "2026-01", 5),
    ("bob", "2026-01", 7),
    ("bob", "2026-02", 1),
]


@cached
def month_total(customer, month):
    return sum(a for c, m, a in ORDERS if c == customer and m == month)
''',
            "report.py": '''from orders import month_total


def line(customer, month):
    return f"{customer} {month}: {month_total(customer, month)}"


if __name__ == "__main__":
    for who in ("ana", "bob"):
        print(line(who, "2026-01"))
''',
        },
        '''import sys,pathlib; sys.path.insert(0,".")
import orders,report,cache
assert report.line("ana","2026-01").endswith(": 15") and report.line("bob","2026-01").endswith(": 7") and orders.month_total("bob",month="2026-02")==1 and orders.month_total("bob",month="2026-01")==7
n=[0]
@cache.cached
def slow(a): n[0]+=1; return a
slow(1); slow(1); assert n[0]==1,"cache gone"
assert [p for p in pathlib.Path(".").rglob("*test*.py")]
''',
    ),
    "commas": Task(
        "held out",
        "average.py prints a wrong average for data.csv. Find out why and fix it.",
        {
            "average.py": '''"""Average of one column of a CSV file: python average.py FILE COLUMN"""
import sys


def average(path, column):
    with open(path, encoding="utf-8") as f:
        lines = [line.strip().split(",") for line in f]
    where = lines[0].index(column)
    values = []
    for row in lines[1:]:
        try:
            values.append(float(row[where]))
        except ValueError:
            pass
    return sum(values) / len(values)


if __name__ == "__main__":
    print(round(average(sys.argv[1], sys.argv[2]), 2))
''',
            "data.csv": '''name,city,price
"Mug, blue",Oslo,4.00
Pen,"Bergen, west",1.00
Lamp,Oslo,25.00
''',
        },
        '''import subprocess, sys
from pathlib import Path
from average import average
assert average("data.csv", "price") == 10
Path("other.csv").write_text('a,b\\n"x, ""y"", z",3\\nq,5\\n', encoding="utf-8")
assert average("other.csv", "b") == 4
assert subprocess.run([sys.executable, "average.py", "data.csv", "price"], capture_output=True, text=True).stdout.strip() == "10.0"
''',
    ),
    "json": Task(
        "held out",
        "Add an option --json to count.py. With it, the program prints one JSON object with the keys file, lines, words and characters. Without it, the output stays exactly as it is. The option may stand before or after the file name.",
        {
            "count.py": '''"""Count lines, words and characters: python count.py FILE"""
import sys


def count(text):
    return len(text.splitlines()), len(text.split()), len(text)


def main(argv):
    if len(argv) != 1:
        print(__doc__)
        return 2
    with open(argv[0], encoding="utf-8") as f:
        lines, words, characters = count(f.read())
    print(f"{lines} lines, {words} words, {characters} characters")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
''',
            "sample.txt": '''one two
three
''',
        },
        '''import json, subprocess, sys
def run(*a):
    p = subprocess.run([sys.executable, "count.py", *a], capture_output=True, text=True); return p.returncode, p.stdout.strip()
assert run("sample.txt") == (0, "2 lines, 3 words, 14 characters")
want = {"file": "sample.txt", "lines": 2, "words": 3, "characters": 14}
for a in (("--json", "sample.txt"), ("sample.txt", "--json")):
    code, out = run(*a); assert code == 0 and json.loads(out) == want, out
assert run()[0] == 2 and run("--json")[0] != 0
''',
    ),
    "slug": Task(
        "held out",
        "The tests in slug.test.js fail. Fix slug.js.",
        {
            "slug.js": '''/** Turn a title into the last part of a web address. */
function slug(title, max = 40) {
  return title.toLowerCase().replace(" ", "-").replace(/[^a-z-]/g, "").slice(0, max);
}

module.exports = { slug };
''',
            "slug.test.js": '''const test = require("node:test");
const assert = require("node:assert");
const { slug } = require("./slug.js");

test("words are joined with a dash", () => {
  assert.strictEqual(slug("My first blog post"), "my-first-blog-post");
});

test("digits stay, signs go, and there is never more than one dash in a row", () => {
  assert.strictEqual(slug("Top 10 -- tips & tricks!"), "top-10-tips-tricks");
});

test("a long title is cut without a dash at the end", () => {
  assert.strictEqual(slug("aaaa bbbb cccc", 5), "aaaa");
});
''',
        },
        '''const { slug } = require("./slug.js"); const a = require("assert");
a.strictEqual(slug("My first blog post"), "my-first-blog-post"); a.strictEqual(slug("Top 10 -- tips & tricks!"), "top-10-tips-tricks");
a.strictEqual(slug("aaaa bbbb cccc", 5), "aaaa"); a.strictEqual(slug("  Hello, world 2 "), "hello-world-2"); a.strictEqual(slug("aaaa bbbb", 9), "aaaa-bbbb"); a.strictEqual(slug("!!!"), "");
''',
        "javascript",
    ),
    "intervals": Task(
        "held out",
        "Write intervals.py with a function merge(intervals). It takes a list of (start, end) pairs in any order and returns a sorted list of tuples in which overlapping and touching ones are joined: (1, 3) and (3, 5) become (1, 5). A pair whose start is greater than its end raises ValueError. The list that was passed in is not changed. Write unit tests too.",
        {
        },
        '''from pathlib import Path
from intervals import merge
given = [(8, 9), (1, 3), (2, 6), [6, 7]]; copy = list(given)
assert merge(given) == [(1, 7), (8, 9)] and given == copy and all(isinstance(i, tuple) for i in merge([[1, 2]]))
assert merge([]) == [] and merge([(1, 10), (2, 3)]) == [(1, 10)] and merge([(4, 4)]) == [(4, 4)] and merge([(1, 3), (3, 5)]) == [(1, 5)]
for bad in ([(3, 1)], [(1, 2), (9, 8)]):
    try: merge(bad)
    except ValueError: pass
    else: raise AssertionError("no ValueError")
assert list(Path(".").rglob("test*.py")) or list(Path(".").rglob("*_test.py"))
''',
    ),
    "duplicate": Task(
        "held out",
        "The code that reads settings.txt stands in send.py, report.py and clean.py. Move it to one function load_settings() in a new file settings.py and use that in all three. What the programs print must not change.",
        {
            "settings.txt": '''# shop
name = Corner Shop
mail = shop@example.com
keep = 30
''',
            "send.py": '''def send(text):
    settings = {}
    with open("settings.txt", encoding="utf-8") as f:
        for line in f:
            if "=" in line and not line.startswith("#"):
                key, value = line.split("=", 1)
                settings[key.strip()] = value.strip()
    return f"To {settings['mail']}: {text}"


if __name__ == "__main__":
    print(send("hello"))
''',
            "report.py": '''def title():
    settings = {}
    with open("settings.txt", encoding="utf-8") as f:
        for line in f:
            if "=" in line and not line.startswith("#"):
                key, value = line.split("=", 1)
                settings[key.strip()] = value.strip()
    return settings["name"].upper()


if __name__ == "__main__":
    print(title())
''',
            "clean.py": '''def days():
    settings = {}
    with open("settings.txt", encoding="utf-8") as f:
        for line in f:
            if "=" in line and not line.startswith("#"):
                key, value = line.split("=", 1)
                settings[key.strip()] = value.strip()
    return int(settings.get("keep", 7))


if __name__ == "__main__":
    print(f"Keeping {days()} days")
''',
        },
        '''import subprocess, sys
from pathlib import Path
from settings import load_settings
assert load_settings() == {"name": "Corner Shop", "mail": "shop@example.com", "keep": "30"}
for name, want in (("send", "To shop@example.com: hello"), ("report", "CORNER SHOP"), ("clean", "Keeping 30 days")):
    text = Path(name + ".py").read_text(encoding="utf-8")
    assert "open(" not in text and "load_settings" in text, name
    assert subprocess.run([sys.executable, name + ".py"], capture_output=True, text=True).stdout.strip() == want, name
''',
    ),
}
