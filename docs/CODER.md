# The Coder: Pronto works on your code

The **Coder** is an agent in Pronto's sidebar, new in v0.4.1. You choose one project folder and say what you want. It reads the code, makes the change, runs the project's tests and tries to fix what fails. It uses a model on your PC through Ollama.

Choosing the folder is your permission to change files in it. The Coder doesn't ask before each edit, so choose the folder with care.

## Use it

1. Open **Coder** under **Agents**.
2. Press **Choose project** at the top and pick the folder. A new, empty folder works too. Pronto refuses a whole drive, your whole user folder, Documents, Desktop and Windows folders.
3. Type what you want, for example:
   - "Fix the crash when the list is empty."
   - "Add a `--json` option to `report.py` that prints the same totals as JSON."
   - "Make a small web page that converts Celsius to Fahrenheit."
   - "Where are the prices calculated?" A question gets an answer and no edits.
4. Watch. The chat shows the latest steps, such as "Editing report.py". Press the stop button or **Ctrl+Alt+X** to stop. Changes made before that stay until you undo them.
5. Read the result. Below the answer, Pronto lists each changed file and what the checks showed. The **Activity** page has every step and the exact lines that changed.
6. Not happy? Type **undo**. That takes back the file changes of the last job that changed files. For older changes, use **History**.

You can attach text files. The Coder can't see pictures you attach.

Say exactly what you want, one thing at a time. "Round the total to two decimals in `invoice.py`" works better than "improve the invoices".

## What happens during a job

A small model writes useful pieces of code but loses track of a long job. So Pronto's own code runs the job and gives the model one small part at a time.

1. **Look.** Pronto lists the files and what they define, reads the project's rules, works out how it is tested, and runs the tests once before anything changes.
2. **Plan.** The model splits the request into at most six steps. A small fix is one step.
3. **Do.** Each step starts a fresh, short conversation. The model reads, edits, runs something and reads the output.
4. **Prove.** After each step that changed something, Pronto checks the changed Python and JSON files for syntax errors and Python for names that are used but never defined, opens changed web pages, and runs the project's tests.
5. **Fix.** What failed goes back to the model with its output, at most three times per step. Pronto stops sooner if the same failure keeps coming back.
6. **Review.** With the checks passed, the model reads the finished change against your request in a fresh conversation, as a colleague would. If it finds a gap, the model closes it, the tests run again and the result is read once more. If that repair breaks the checks and can't be put right, Pronto goes back to the version that passed and tells you what the review said.
7. **Report.** Pronto writes the file list and the check result itself, from the files on disk and the test output. The model writes only the text above them.

The end of a report looks like this:

> **Files**
> - `report.py` changed, +14 −2
> - `test_report.py` new, +22 −0
>
> **Checked:** `python -m unittest discover` passes, after 1 fix.

**Not finished** means a check still fails. **Not checked by a test** means no check could be made, so try the result yourself.

### Which tests it finds

| Your project has | Pronto runs |
| --- | --- |
| A `test` script in `package.json` | `npm test` |
| Python tests that all use `unittest` | `python -m unittest discover` |
| Other Python tests | `python -m pytest -q` |
| `.test.js`, `.test.mjs` or `.test.cjs` files | `node --test` |

For other languages the Coder can edit files, but Pronto doesn't find the tests by itself.

### Web pages

If a page, script or style sheet changed and the project has no `package.json`, Pronto opens up to four affected pages in Edge or Chrome, out of sight. The page can load files of your project and nothing else: no websites, no other program on your PC. Script errors and missing files count as failures. It doesn't look at the layout or click anything, so look at the page yourself. If neither browser is installed, this check is skipped.

### Looking things up

Small models invent functions that don't exist. The Coder can look up the real definition of a name such as `json.dumps` or `react.useState`. It reads the source in your project, in the project's `.venv` or `node_modules`, and in Python itself. Nothing is downloaded, and looking up doesn't run the package.

## What runs in the sandbox, and what asks first

| Action | What happens |
| --- | --- |
| Read, search, create or edit a file in the project | Done at once, and recorded for undo |
| Run plain Python or Node, such as `python -m unittest` or `node --test` | Runs in the Windows sandbox on a **copy** of the project: no internet, no access to your other files. 40 seconds at most, and 3 minutes for the project's tests. |
| Any other command, or one the sandbox can't handle | **Asks first**, with the exact command and the reason |
| Delete a file | **Asks every time** |
| Open or change a file outside the project, or Git's own files | Refused |
| Change a test that was there before the job | New tests can be added to the file. Changing or removing existing ones is refused, unless you ask for that |

Files a program writes in the sandbox stay in the copy until the step ends and never reach your project. The copy leaves out folders such as `.git`, `.venv` and `build`.

**When you approve a command, it leaves the sandbox.** It runs in PowerShell with your own rights and internet access, for up to five minutes. If you don't know what it does, choose **Deny**; the Coder then looks for another way. **Approve once** also covers the same command later in that job, until the Coder changes a file; then it asks again. **Approve for this job** covers exactly that command until the job ends, also after a file changed. Every other command asks. Commands that delete outside the project, delete the whole project or Git's files, erase disks or hide what they run are refused.

**Keys and tokens stay behind.** An approved command doesn't get environment variables of Pronto that look like a key, token or password, such as `GH_TOKEN`. To pass one on purpose, name it in the environment variable `PRONTO_PASS_ENV` and restart Pronto. In PowerShell: `setx PRONTO_PASS_ENV "GH_TOKEN,NPM_TOKEN"`. This also applies to PowerShell commands in the chat and to MCP servers on your PC. The command still has your rights, so it can read files and the settings Windows keeps for your account.

**Third-party packages usually mean a question.** The sandbox has Python and its standard library, not your packages. If a test needs `requests` or `pytest`, Pronto asks to run it outside the sandbox. There it uses the Python in your project's `.venv`, if it has one. Projects that use only the standard library, or packages in `node_modules` with a test script that starts with `node`, can often run without asking. Node has to be installed under Program Files for the sandbox to use it.

**The limits of undo.** Undo leaves a file alone if it changed again after the job, and tells you. For an approved command, Pronto compares the project before and after so those changes can be undone too, unless the project is over 60 MB or 5,000 files. If you edit files yourself while such a command runs, undo takes your edits back too. A copy of them stays in the `undo` folder of Pronto's data. It can't undo what a command did outside the project folder, or in folders such as `.venv`, `node_modules` and `build`. Use Git or keep a backup for work that matters.

## Tell it your project's rules

Put a file called `PRONTO.md` in the project folder. Pronto gives it to the model with every job. If there is no `PRONTO.md`, it uses `AGENTS.md`.

```markdown
- Python 3.11, standard library only.
- Prices are whole cents, never floats.
- Every new function gets a test in tests/.
- Don't change anything in legacy/.
```

Keep it short: only about the first 1,800 characters are used. The rules guide the model; they don't block it.

[Skills](SKILLS.md) you added work here too. For example, "use the api-style skill and add an endpoint for orders".

## Choose a model for it

The model matters more than any setting. A bigger one makes fewer mistakes, as long as it fits your PC.

- **For the Coder only:** open the Coder, press **Ctrl+I** for its details and choose under **Model**.
- **For all coding:** choose **Tools & MCP → Coding model**. The Coder uses it if you chose none for the Coder itself.
- If you chose neither, it uses Gemma 4 12B when that is installed (`ollama pull gemma4:12b`, 8 GB), and otherwise Pronto's chat model.

Choose a model that can use tools. The Coder gives it a context of at least 8,192 tokens, so it can need more memory than a short chat.

## What we measured

We gave the Coder 12 small jobs, such as fixing bugs, adding commands to a program, renaming a function across files and building a web page. A check the model never saw then decided whether the result was right. Nobody was there to approve commands. "Said it passes" counts reports that claimed passing checks although our own check failed.

| Model | Practice jobs right | Held-out jobs right | Said it passes, but wrong | Typical time |
| --- | ---: | ---: | ---: | ---: |
| Gemma 4 12B | 21 of 21 | 14 of 15 | 1 | 24 s |
| Qwen3.6 35B-A3B | 7 of 7 | 4 of 5 | 1 | 60 s |
| Qwen3-VL 8B | 6 of 14 | 0 of 10 | 3 | 39 s |

Read these numbers with care:

- We improved the Coder with the 7 practice jobs until they passed. The 5 held-out jobs were not used for that, but they are only five, and small. Real projects are harder.
- Gemma ran three rounds, the 8B two and the 35B one. Three earlier versions of the Coder got 34, 35 and 36 of 36 with Gemma, so expect a miss now and then.
- Everything ran on one PC with an RTX 4070 Ti SUPER (16 GB). The 35B model is larger than that card's memory, which makes it slower.

**So use Gemma 4 12B if it fits, and don't expect much from an 8B model.** To repeat this, see [the benchmark](../benchmarks/README.md#coding).

## Limits

- **Small local models make mistakes.** They misread requests, miss cases and sometimes stop halfway. Read the changed lines before you rely on them.
- **Passing tests only prove what the tests check.** If the Coder wrote the tests itself, they can share its mistake.
- **One thing at a time.** One graphics card runs one model at useful speed, so steps run one after another. A job with several steps can take minutes.
- **Large projects are harder.** The model sees a map of the project and opens the files it thinks it needs, so it can miss one. Projects over 200 MB can't be copied to the sandbox, so their tests ask first.
- **Slow tests count as failed.** In the sandbox a test run has 3 minutes.
- **Servers and programs with windows** never end by themselves, so Pronto stops them and can't check them fully.
- **Python and JavaScript work best.** Only these run in the sandbox, and only Python and JSON files get a syntax check of their own.
