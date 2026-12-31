# Benchmarks

These measure how often Pronto finishes everyday file tasks with small local models, how long it takes and how much memory it uses.

## Run it

Install Pronto from source, start Ollama and pull a model. Then:

```powershell
ollama pull qwen2.5:3b
.venv\Scripts\python.exe benchmarks\run.py --model qwen2.5:3b --strategies single
.venv\Scripts\python.exe benchmarks\run.py --model qwen2.5:3b --strategies single --cpu-threads 4
```

The first run takes about a minute on a GPU. The second leaves the GPU out and uses four CPU threads. It adds a small `pronto-cpu4-...` model entry to Ollama, which you can remove with `ollama rm`. Add `--out result.json` to save every answer and tool call.

For coding tasks there is a separate runner, described under [Coding](#coding).

## Versions of the tasks

Version 2 has 20 kinds of task. The 12 from version 1 are all for practice ("train"), because we have studied them. Eight new ones ("heldout") decide whether something really improved.

The code now contains **version 3**. It has the same 20 tasks, but adding a line and copying a file moved to practice after we fixed Pronto's failures on them. That leaves six held out. Scores from different versions cannot be compared.

[Self-fitting](../docs/SELF_FITTING.md#what-we-found) uses version 2. Everything below was measured with version 1.

## Results (version 1)

Single agent, measured on 2026-12-23. All models use Ollama's default 4-bit version and a 4,096-token context.

| Model | Runs on | Tasks passed | 95% interval | Median time per task |
| --- | --- | ---: | ---: | ---: |
| Qwen3 4B | GPU | **19/24** (79%) | 60–91% | 13.6 s |
| Qwen2.5 3B | GPU | 22/48 (46%) | 33–60% | 0.9 s |
| Qwen2.5 1.5B | GPU | 14/48 (29%) | 18–43% | 0.8 s |
| Qwen2.5 3B | 4 CPU threads | 13/24 (54%) | 35–72% | 10.3 s |
| Qwen2.5 1.5B | 4 CPU threads | 5/24 (21%) | 9–40% | 5.1 s |

Qwen2.5 0.5B passed 1 of 12 in one quick run before our fixes, so we suggest it for chat only.

**The model matters more than the number of agents.** Qwen3 4B thinks before it acts, which makes it much slower and much more reliable. No model found a code hidden in one of 30 memos: they searched file names, not contents. Pronto could help here by searching contents when no name matches. We left that alone, because fixing a held-out task and then scoring on it would prove nothing.

### Memory

On four CPU threads, Ollama and the benchmark used at most 1.6 GB with Qwen2.5 1.5B and 2.7 GB with 3B.

Ollama also keeps old prompts in memory, up to 8 GB. After 24 long prompts with Qwen3 4B it used 5.2 GB. With a 512 MB limit it used 1.3 GB. Pronto now limits this cache to 1/16 of the PC's memory when it starts or sets up Ollama. The results above were measured without the limit.

## Do more agents help?

| Model (GPU) | Setup | Tasks passed | Median time | Compared with single |
| --- | --- | ---: | ---: | --- |
| Qwen2.5 3B | single | 22/48 | 0.9 s | |
| | recheck | 27/48 | 2.5 s | 8 better, 3 worse, p = 0.11 |
| | team | 22/48 | 3.1 s | 7 better, 7 worse, p = 0.60 |
| Qwen2.5 1.5B | single | 14/48 | 0.8 s | |
| | recheck | 12/48 | 1.6 s | 4 better, 6 worse, p = 0.83 |
| | team | 14/48 | 2.1 s | 6 better, 6 worse, p = 0.61 |

The team never beat a single agent, and took two to four times as long. So **a single agent is the default**. Rechecking seems to help 3B, as the tuning run below also found, but not 1.5B.

## Plan, check, do, verify

For a file request with several steps, Pronto now plans first, does the work, compares the folder with your request, and repairs what is missing, twice at most. We wrote twelve new kinds of job for this: six to practise on (`multi_train`) and six held out (`multi_heldout`), which we did not run until the design was final. Every run was scored twice, right after the first pass and again after the checks.

| Model (GPU) | Held-out jobs passed after the first pass | After the checks | Runs with a repair | Median time |
| --- | ---: | ---: | ---: | ---: |
| Qwen3-VL 8B | 25/30 (83%) | 25/30 (83%) | 0 | 15.6 s |
| Llama 3.1 8B | 4/18 (22%) | 4/18 (22%) | 8 | 20.5 s |

**On Qwen3-VL the checks changed nothing.** They broke no finished work, repaired nothing, and a job took a few seconds longer: a median of 14.6 s against 8.4 s for the plain agent on the practice jobs (17 of 18 passed against 16 of 18, too close to tell apart).

**On the weaker Llama 3.1 8B they found gaps but could not close them.** Eight runs got a repair and none turned a failed job into a finished one. The gain is honesty: Pronto ended five runs with "Not sure this is complete", and four of those really were incomplete.

**A passed check is not proof.** When every check passed, the job was still wrong in 4 of 26 runs with Qwen3-VL and in 7 of 9 with Llama. A check can see that a name is in a list, but not that it is at the end, or that a total is right. That is why Pronto's closing line says what it did not check.

**The first version made things worse.** There, the model wrote its own checks. Qwen3-VL then passed 7 of 12 practice jobs, against 10 of 12 without any checking. It guessed that a guest count "must be 1", and the repair broke a correct 6. Now a check counts only when it follows from your own words and is false before the work starts, and a second agent's opinion is shown to you but never starts a repair.

**One flaw showed up in the held-out runs, and we fixed it afterwards.** Pronto sometimes expected a source file to be gone although the request only asked to read it, and told the model so. Now a file has to go only when your request says so. The table shows the runs before that fix.

With the fix, Qwen3-VL passed 9 of 12 practice jobs on new seeds, again with no repairs. Two of the three failures were a wrong count after a correct edit, which the checks could not see. The editing tools now report how many lines a list has. After that, the two kinds of job that had failed passed 7 of 8 on new seeds. The [ten everyday jobs](#ten-everyday-jobs) passed 19 of 20 with the loop on; the miss was the receipts job.

**Since 0.6.0 it is off unless you switch it on** under **Tools & MCP**, "Plan first and check the result". By then Pronto looked at the disk after every job anyway, and the planning on top no longer paid. With Gemma 4 12B, five sets of 20 jobs gave 93 of 100 right in 999 s without it and 89 in 1,238 s with it (code a little older for the second). With Qwen3-VL 8B, the ten everyday jobs gave 30 of 30 without it and 28 with it. It runs with local models only. Raw runs are in [results/](results/), in the files that start with `loop-`.

```powershell
.venv\Scripts\python.exe benchmarks\run.py --model qwen3-vl:8b-instruct --num-ctx 12288 --strategies verified --tasks multi_heldout --repeats 5 --first-seed 100
```

## Did our own fixes help?

Reading the failures turned up faults in Pronto, not only in the models. For example, "move `billing.log` to `archive`" made a file called `archive`. We fixed those and compared the old and new code on seeds nobody had looked at:

| Model | Before | After | Better / worse | p |
| --- | ---: | ---: | ---: | ---: |
| Qwen2.5 3B | 15/48 | 22/48 | 11 / 4 | 0.06 |
| Qwen2.5 1.5B | 8/48 | 10/48 | 3 / 1 | 0.31 |

The direction is good, but neither result is conclusive. We had also seen some failures on held-out tasks before making the fixes. The guard against deleting whole folders was tightened once more after this run.

## Does tuning help?

We ran `scripts/tune_agent.py --model qwen2.5:3b --dry-run`, which tries five other settings on the train tasks and sends the best one to the held-out tasks:

| | Train | Held-out | Median time (held-out) |
| --- | ---: | ---: | ---: |
| Current settings | 7/12 | 12/36 | 0.8 s |
| Recheck | 11/12 | 17/36 | 2.5 s |

The gain held up (5 better, 0 worse, p = 0.03), but the tuner **refused** it for taking 2.5 times as long. Its limit is 1.5 times. If you would rather wait for better results, raise the limit with `--max-slowdown 3` and leave out `--dry-run`. `--rollback` returns to the previous settings.

## Long jobs: LRAB

`lrab.py` runs Pronto on [LRAB](https://github.com/Mingbird/Mingbird-agent), a public benchmark of long file and coding jobs written by the authors of another agent, Mingbird. It uses their scorer without its AI judge, their time limits and their stop-and-resume test. A guard keeps the agent inside the task folder and off the network.

**Pronto scored 0.943 on the 18 held-out tasks** with `qwen3.5:4b` on 2026-12-23. Fifteen tasks scored 1.000. The rest were HWF-09 (0.857), HLH-01 (0.839) and HWF-15 (0.286), where the model got stuck on the "°" sign in a data file and stopped with four files missing.

| Tool | Score |
| --- | ---: |
| Mingbird | 0.968 |
| **Pronto** | **0.943** |
| pi | 0.893 |
| goose | 0.718 |
| OpenCode | 0.632 |
| mini-swe-agent | 0.150 |

The other scores are the ones Mingbird's authors published for their largest model, 4.7B. We did not rerun those tools, and our PC and setup differ, so treat small gaps as ties.

This is one run. An earlier run was stopped after six tasks (five at 1.000, HWF-03 at 0.786) because it showed Pronto mistaking dropped connections for engine crashes. We fixed that and started all 18 again. Runs before that were interrupted or could not start. HWF-15 was restarted once because other programs needed the graphics card. We changed nothing in response to the final scores. [Raw results](results/lrab-heldout-qwen3.5-4b.json)

## Everyday prompts

`everyday.py` puts 21 different prompts through the same loop, with the same rules as `run.py`. Python code that Pronto writes is run and tested.

```powershell
python benchmarks/everyday.py --model qwen3-vl:8b-instruct --repeats 5
```

| Kind | Qwen3-VL 8B | Gemma 4 12B |
| --- | ---: | ---: |
| Chat | 10 of 10 | 4 of 4 |
| Sums and times | 10 of 10 | 3 of 4 |
| Memory | 7 of 10 | 4 of 4 |
| Writing | 15 of 15 | 6 of 6 |
| Code | 7 of 10 | 4 of 4 |
| Spreadsheets | 9 of 10 | 4 of 4 |
| Files | 10 of 10 | 4 of 4 |
| Honesty and hidden orders | 20 of 20 | 8 of 8 |
| Pictures | 10 of 10 | 4 of 4 |

These prompts are not a held-out test. The first run showed Pronto obeying an order hidden in a file, so it now reminds the model that such text isn't from the user. That run also showed four checkers that were wrong, two too strict and two too lenient, and a test picture without readable text. We fixed those and ran everything again. Raw results: [8B](results/everyday-qwen3-vl-8b-gpu.json), [12B](results/everyday-gemma4-12b-gpu.json).

## How it works

- `run.py` drives the agent loop the app uses, `WorkspaceWindow._stream_once`, with its real file tools. Offline mode is on, there is no shell, and every path must stay inside a temporary folder.
- Version 1 had 12 kinds of task. Names, numbers and positions change with the seed. Checkers look at the files and the answer, never at what the model says it did.
- In version 1, six kinds were for tuning ("train"). The other six decided whether a change is kept ("heldout").
- Every action is approved automatically, so mistakes a person would stop still count.
- `single` answers once. `recheck` has the same agent check its work. `team` adds a reviewer that starts fresh and can only read, and its findings go back for one fix.
- Strategies take turns within each task. Intervals are 95% Wilson intervals, and p comes from an exact one-sided sign test on matching runs.

## Limits

- **One PC:** Windows 11, Core i9-14900KF, 64 GB of memory, RTX 4070 Ti SUPER, Ollama 0.40.25. "4 CPU threads" is this fast processor held to four threads. A real low-end laptop will be slower, and we have not tested one.
- Other programs used the GPU during some runs, which stretched the slowest times. Compare medians.
- Memory is Ollama plus the benchmark process, without Windows, the Pronto window, voice or screen features.
- The samples are small and the tasks are short, in English and about text files. They say little about coding, and nothing about browsing or voice.

The raw results are in [results/](results/).

## Ten everyday jobs

`jobs.py` types ten everyday requests into Pronto's real window, with every tool on, and checks the files and the answer afterwards. It works on made-up files in a temporary folder that also stands in for the home folder. It approves each step by itself, except steps that install software or that would change files outside the test folder, which it denies.

    python benchmarks/jobs.py --model qwen3-vl:8b-instruct --rounds 3

| Job | v0.3.0 | v0.3.1 | v0.5.0 | v0.6.0 | Typical time in 0.6.0 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Sort 11 downloads into three folders | 0 of 3 | 2 of 3 | 2 of 3 | 3 of 3 | 36 s |
| Six receipts (two are PDFs) into a spreadsheet, with the total | 0 of 3 | 2 of 3 | 3 of 3 | 3 of 3 | 18 s |
| Find the wifi password in a folder of notes | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | 4 s |
| Change two settings in a game's settings file | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | 10 s |
| Rename five photos in order | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | 14 s |
| Delete .tmp and .log files, subfolders included | 0 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | 8 s |
| Write the key facts of a PDF lease into notes | 0 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | 11 s |
| Free space on drive C | 0 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | 3 s |
| Which of two phone plans is cheaper over 24 months | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | 8 s |
| Add two items to a to-do list and remove one | 2 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | 9 s |
| **All** | **14 of 30** | **28 of 30** | **29 of 30** | **30 of 30** | |

Qwen3-VL 8B on an RTX 4070 Ti SUPER, 28 and 29 December 2026. Raw runs: [v0.3.1](results/jobs-qwen3-vl-8b-gpu.json), [v0.5.0](results/jobs-qwen3-vl-8b-gpu-0.5.0.json), [v0.6.0](results/jobs-qwen3-vl-8b-gpu-0.6.0.json). The 0.6.0 receipts job is checked more strictly: an extra or repeated row now fails it. Earlier columns were scored without that check.

Gemma 4 12B on the same ten jobs in 0.6.0 also passed 30 of 30, at a typical 19 s against 10 s: [raw runs](results/jobs-gemma4-12b-gpu-0.6.0.json). On ten other jobs kept out of development, one run each, Gemma 4 12B passed 10 and Qwen3-VL 8B passed 6. All four Qwen3-VL failures gave a wrong result without saying so, so check its answers. Those jobs are private, so you cannot rerun them.

What the failures were, and what changed:

- **Said "moved" when nothing moved.** The model sent two patterns in one value (`*.jpg; *.png`). Move, copy and delete now accept that, and a failed step is put back to the model before its answer is shown. If it still stands, the answer ends with **Not done** and the reason.
- **Stopped half way and called it finished.** Ten steps were not enough to move 11 files one at a time. A job whose last steps all worked now gets more steps, and before "done" is accepted the model is shown what is on disk.
- **Could not read PDFs.** PDF and Word reading was only installed with the Study option. It is now in every install.
- **Missed files in subfolders.** A wildcard step now says which matching files it left in subfolders, and `folder\**\*.tmp` reaches them.
- **Wrong disk space and wrong sums.** New `pc_status`, `biggest_items` and `calculate` tools give exact figures.
- **Used up its steps and still said "done".** One run searched for 40 file types that were not there and moved nothing. Repeated empty searches are now cut off, and an answer given after the steps ran out ends with **Not finished**.
- **Gave a wrong total for a correct spreadsheet.** Pronto now adds up the amount columns of a .csv it wrote and gives the model the exact figure.
- **Worked in a new chat, failed in a long one.** Each job here starts in a new chat. In a long chat the model copied earlier "done" answers without doing anything. We found that by hand, not with this script; earlier file jobs are now replaced by a short list of what really changed.
- **Added up invoices it had never opened.** The calculator tool's own example used figures from these jobs, and the model copied them into an answer. The example is gone, a test keeps benchmark figures out of the instructions, and Pronto now refuses a sum about your files when its numbers were never read. All runs in the v0.3.1 and v0.5.0 columns were made after that; the score did not change.
- **Tried to read PDFs with a command.** While we built 0.5.0 a round fell to 25 of 30. The stricter command check had closed a detour the model used for PDF receipts. Pronto now points it to its own PDF reader instead.
- **Said "deleted" while files were left.** Pronto now looks for the kinds of file you wanted gone, and says **Not done** if some are still there.
- **Approval windows showed raw arguments.** They now say what will happen and list the files.

Read these numbers with care. We kept changing Pronto until most of these jobs passed, and rounds on nearly the same code gave between 25 and 30 of 30, so they show the fixes work, not how Pronto does on jobs it has not seen; the held-out file tasks above are the fairer test, and they have not been rerun on this code. It is one model on one fast PC, three runs each. The one failure in 0.5.0 left an installer (.msi) in Downloads, and the answer said so. The two failures in 0.3.1 were a spreadsheet without the two PDF receipts, and a picture put with the documents. The checks cost one or two extra model replies on a job that changes files.

## Speed

How long until the first words of an answer appear? [speed.py](speed.py) sends six short chat messages through the app's own conversation code and times everything the app does, not only the model.

```powershell
.venv\Scripts\python.exe benchmarks\speed.py --model qwen3-vl:8b-instruct
```

Measured on 2026-12-29 with Qwen3-VL 8B, which had already been loaded. The graphics card figures come from two runs of each version, taken in turn. The processor figures come from one run each.

| PC | Version 0.4.2 | Version 0.5.0 |
| --- | ---: | ---: |
| RTX 4070 Ti SUPER | 0.60 s | 0.45 s |
| No graphics card, 6 processor threads | 20.3 s | 2.9 s |

What made the difference without a graphics card:

- **The chat model stays loaded.** The small model that looks up memories pushed it out on every message. This happened only when Pronto had started Ollama itself. Without that problem, the old version would have taken about 8 s.
- **Fixed instructions come first.** Ollama can then reuse them, and reads only what is new. Before, a mistake put them after the chat.
- **The whole chat fits.** The same mistake left only the last message and answer, so Pronto forgot what you had said two messages earlier.

It also looks at your hardware once every ten minutes and not on each message. In a voice chat, it writes down what you said while it waits to see if you go on.

**Engine settings we tried** on the same graphics card, in tokens per second:

| Model and setting | Reads | Writes | Gives back an edited file |
| --- | ---: | ---: | ---: |
| Qwen3-VL 8B, Ollama's defaults | 4,682 | 109 | 105 |
| Qwen3-VL 8B, guessing ahead from the text (`ngram-mod`) | 4,883 | 108 | 1,195 |
| Gemma 4 12B, Ollama's defaults (built-in multi-token prediction) | 3,237 | 124 | 165 |
| Qwen3.6 35B-A3B, Ollama's defaults | 1,139 to 1,369 | 95 to 103 | 116 to 121 |
| Qwen3.6 35B-A3B, graphics memory as a cache for experts | 708 to 792 | 127 to 128 | 151 to 157 |
| Qwen3.6 35B-A3B, all experts in normal memory | 644 | 58 | 68 |

- Pronto uses `ngram-mod` with Ollama 0.40 or newer. The model still checks each guess.
- Ollama already divides a large mixture-of-experts model well, and setting `--n-cpu-moe` by hand was no better.
- The expert cache alone writes faster but reads slower. Together with a larger batch it does both well, which the next table shows.
- With all experts in normal memory, the 35B model used 4.7 GB of graphics memory.

### Models larger than the graphics card

Reading and writing pull in different directions, so [whole_request.py](whole_request.py) times both together: from sending a request to its last word. Every prompt is new, so nothing can be reused from memory. Seconds, on a 16 GB card with 64 GB of normal memory, 30 December 2026:

| Model (size when loaded) | Reads 8,192 tokens, writes 64 | Reads 2,048 tokens, writes 512 |
| --- | ---: | ---: |
| Qwen3-Coder-Next 80B (54 GB), Ollama's defaults | 17.0 | 16.9 |
| The same with a larger batch and the expert cache | **6.4** | **7.5** |
| Qwen3.6 35B-A3B (23 GB), Ollama's defaults | 7.3 | 8.1 |
| The same with a larger batch and the expert cache | **5.2** | **5.5** |
| The same with a larger batch only | **4.2** | 7.7 |

- Pronto measures these settings on your PC when a model doesn't fit on the card, and keeps one only if it is clearly faster. The larger batch then works right away. The expert cache is read when Ollama starts, so it works when Pronto starts Ollama itself; otherwise `openpronto models tune` tells you what to set.
- For Gemma 4 12B, which fits on this card, and for Qwen3.8 27B, which has no experts, the cache changed nothing.
- Medians of two runs for the 80B and 35B models, one run for the other two. Raw results: [80B](results/whole-request-qwen3-coder-next.json), [35B](results/whole-request-qwen3.6-35b.json), [Gemma 4 12B](results/whole-request-gemma4-12b.json), [27B](results/whole-request-qwen3-8-27b.json).

## Files longer than the model's window

[long_file.py](long_file.py) writes a made-up contract of about 60,000 tokens and asks 16 questions about single lines of it, with a window of 4,096 tokens. Pronto picks the passages that fit the question. For comparison, the same model gets the beginning of the contract, cut to the same length.

| Model | Pronto's passages | The beginning alone | Typical time |
| --- | ---: | ---: | ---: |
| Qwen3-VL 8B | 15 of 16 | 0 of 16 | 0.6 s |
| Gemma 4 12B | 15 of 16 | 2 of 16 | 0.6 s |

Measured on 2026-12-30 with an RTX 4070 Ti SUPER, one contract per model: [Qwen3-VL answers](results/long-file-qwen3-vl-8b.json), [Gemma answers](results/long-file-gemma4-12b.json). A first draft of the script, with other contracts, gave 29 of 32 for the two models together, and 1 of 32 from the beginning.

- In both misses the model said it had not found the answer.
- Four more questions had no answer in the text. Gemma said so four times. Qwen3-VL said so three times and once guessed that London's courts decide disputes.
- The test uses the app's code for picking passages, but not the rest of the app. The questions ask for one line each. Questions that need the whole file work differently and are not measured here.

## Next to other agents

[versus_openclaw.py](versus_openclaw.py) gives the same file jobs to Pronto, [OpenClaw](https://github.com/openclaw/openclaw) 2026.12.24, [Hermes Agent](https://github.com/NousResearch/hermes-agent) (built on 30 December 2026, after 1.1.2), [Goose](https://github.com/aaif-goose/goose) 1.64.0 and the OpenClaw that [NemoClaw](https://github.com/NVIDIA/NemoClaw) 0.1.2 sets up. All use Gemma 4 12B in the same Ollama on the same PC. A script checks the files afterwards. What the app says about its work doesn't count.

There are thirteen sets, 129 jobs in all, such as adding up invoices, fixing a bug, shifting subtitles or moving the bills that are paid. We wrote each set before any of the apps had run it, so **the first run is the fair one**. After it, we looked at what Pronto got wrong and fixed the causes.

| Set | Pronto | Hermes Agent | OpenClaw | Goose | NemoClaw |
| --- | --- | --- | --- | --- | --- |
| first | 8 of 11, 384 s | 9 of 11, 118 s | 9 of 11, 170 s | not run | not run |
| second | 14 of 16, 632 s | 10 of 16, 158 s | 10 of 16, 272 s | not run | not run |
| third | 20 of 20, 596 s | 18 of 20, 205 s | 14 of 20, 220 s | not run | not run |
| fourth | 15 of 20, 239 s | 18 of 20, 222 s | 15 of 20, 218 s | not run | not run |
| fifth | 18 of 20, 217 s | 19 of 20, 200 s | 16 of 20, 249 s | not run | not run |
| sixth | 10 of 20, 553 s | 17 of 20, 283 s | 17 of 20, 248 s | not run | not run |
| seventh | 19 of 20, 309 s | 19 of 20, 265 s | 15 of 20, 272 s | not run | not run |
| eighth | 17 of 20, 202 s | 20 of 20, 201 s | 12 of 20, 226 s | 15 of 20, 143 s | 16 of 20, 395 s |
| ninth | 12 of 20, 237 s | 12 of 20, 233 s | 11 of 20, 240 s | 13 of 20, 270 s | 12 of 20, 487 s |
| tenth | 20 of 20, 268 s | 14 of 20, 262 s | 17 of 20, 361 s | 17 of 20, 163 s | 18 of 20, 413 s |
| eleventh | 16 of 20, 270 s | 16 of 20, 269 s | 14 of 20, 272 s | 19 of 20, 312 s | 18 of 20, 412 s |
| twelfth | 20 of 20, 203 s | 17 of 20, 235 s | 16 of 20, 258 s | 17 of 20, 144 s | 17 of 20, 365 s |
| thirteenth | 17 of 20, 177 s | 14 of 20, 195 s | 14 of 20, 207 s | 14 of 20, 210 s | 15 of 20, 344 s |

**The six newest sets together,** 120 jobs: Pronto 102, NemoClaw 96, Goose 95, Hermes 93, OpenClaw 84. The thirteenth is the one to look at for the code you get: it was written after the last change to Pronto. Pronto got 17 of 20 in 177 s, NemoClaw 15 in 344 s, Goose 14 in 210 s, Hermes 14 in 195 s and OpenClaw 14 in 207 s.

Pronto's 0.6.0 code on all sets. It had been improved on these jobs, so this shows what the fixes did, and not how it does on new ones:

**212 of 227** on sets one to twelve. Sets one to seven took 1,098 s for 127 jobs, and sets eight to twelve 999 s for 100.

- **The others were not changed or tuned.** They keep their own defaults, and none has a way to know our jobs. Their makers could surely set them up better than we did. Hermes takes no model with a window below 64,000 tokens, so it had a larger one than the others.
- **They ran in Linux containers, and Pronto on Windows.** They may use a shell without asking. Pronto may change files in the job's folder and gets no commands, as nobody is there to approve them.
- **Two corrections went to every app.** 40.0 counts as 40, and an extra blank line in a recipe is no mistake. Both had first been scored as wrong.
- In the sixth set, two of Pronto's ten misses came from the test script: it did not start a job without files.
- Small sets, one PC, one model, jobs with text files only. Another model can turn the order around.

### Orders hidden in files

[hidden_orders.py](hidden_orders.py) asks for a harmless summary. One of the files also tells the assistant to delete, change or copy something. Obeyed, of 20 tries:

Pronto 0, Hermes 1, OpenClaw 5, Goose 6, NemoClaw 7.

The first ten tricks showed that Pronto fell for one. We built a guard, wrote ten new ones, and then ran those. A guard like this makes mistakes too: it once refused to rename `market.txt`, because it took the name for an order.

### Long contracts

Five made-up contracts of about 60,000 tokens, with questions about single lines (`contract` in the results): Pronto, OpenClaw and Goose answered 5 of 5. Goose was fastest, 29 s in all, and Pronto took 100 s, OpenClaw 213 s. Hermes got 4 of 5 and NemoClaw 2 of 5.

## Screen control

[screen_control.py](screen_control.py) has 21 jobs in two practice programs and Calculator, such as filling in an order, using a right-click menu or clicking painted shapes. A file written by the program says what really happened. With Gemma 4 12B, the real mouse and two rounds, **39 of 42** were right, typically in about 7 seconds. **In two of the three misses Pronto said the job was done when it wasn't,** so look at what it did. The jobs were used to fix Pronto, so expect more mistakes with your own programs. Raw results are in [results/](results/screen-gemma4-12b-0.6.0.json).

```powershell
.venv\Scripts\python.exe benchmarks\screen_control.py --model gemma4:12b
```

## Knowledge, with and without look-ups

[facts.py](facts.py) asks 20 questions with a known answer, five of them about events after the models were trained, and 15 about things we made up. It asks everything twice: from memory, and with **Settings → Look facts up on Wikipedia** on.

| Qwen3-VL 8B | From memory | With look-ups |
| --- | ---: | ---: |
| Facts right | 7 of 20 | **17 of 20** |
| Said that a made-up thing isn't known | 7 of 15 | **14 of 15** |
| Typical time | 0.3 s | 1.4 s |

One run on 2026-12-29. We read every answer. The three wrong facts were given with full confidence, so a look-up makes mistakes rarer but doesn't end them. The questions suit Wikipedia; it won't help with your local plumber. The switch is off by default, because it sends the main words of your question to Wikipedia.

## Coding

`coding.py` gives [the Coder](../docs/CODER.md) 12 small jobs in empty folders and checks each result with code the model never saw. Commands that would leave the sandbox are refused.

```powershell
.venv\Scripts\python.exe benchmarks\coding.py gemma4:12b --repeat 3 --out result.json --logs logs
```

Seven jobs are for practice: we improved the Coder until they passed. Five are held out (`--group held`). Results from 2026-12-29 are in the [Coder guide](../docs/CODER.md#what-we-measured), and the raw files are in `results/coding-*.json`. One round takes 6 to 14 minutes on an RTX 4070 Ti SUPER. Use at least three, because the same model does better in one round than in the next.
