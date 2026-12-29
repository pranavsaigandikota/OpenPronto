# Scripts

You don't need these to use Pronto. Run them from the project folder with Pronto's own Python, for example `.venv\Scripts\python.exe scripts\verify_offline.py`.

## Set up and run

| Script | What it does |
| --- | --- |
| `install_openpronto.ps1`, `uninstall_openpronto.ps1` | Used by `Install-OpenPronto.bat` and the uninstaller |
| `setup_ollama.ps1` | Sets Ollama's options and downloads the models for a developer setup |
| `run_debug.bat` | Starts Pronto with a console window that shows errors |
| `autostart_windows.ps1` | Starts Pronto when you sign in to Windows, or stops doing so |
| `enable_wol.ps1`, `send_wol.ps1` | Wake-on-LAN: prepare this PC, and wake it from another one |
| `install_wan.py`, `install_animate.py`, `start_openjutsu.ps1` | Files and programs for video. Large downloads, and they need an NVIDIA graphics card. |

## Check and measure

| Script | What it does |
| --- | --- |
| `run_tests_parallel.py` | Runs the unit tests |
| `verify_offline.py` | Tries to get past offline mode and fails if anything does |
| `fit_check.py` | Tests your models on real tasks and picks the best one. [Guide](../docs/SELF_FITTING.md) |
| `tune_agent.py` | Tries agent settings and keeps one only if held-out tasks show a gain |
| `benchmark_ledger.py`, `benchmark_orchestrator.py`, `verify_audit.py` | For the experimental libraries that the app doesn't use |

The [benchmarks](../benchmarks/README.md) have their own folder.

## Skill library

`build_library.py` checks the skills in `library/` and writes `library/index.json` and `site/skills/`. With `--check` it changes nothing. [How to make a skill](../docs/MAKE_A_SKILL.md)

## Build a release

`make_icon_font.py` draws the icons for the Mac, and `open_and_check.py` opens the real window, looks at every page and has a short chat.

`build_release.ps1` packs the files, `verify_installer.ps1` checks the package, and `test_clean_install.ps1` installs, opens and uninstalls it. The last one is meant for a throwaway PC.

## Manual checks for developers

These try one part of Pronto by hand. Many need Ollama, a screen or a device, so the unit tests don't run them. The first lines of each file say what it needs.

- **Chat and actions:** `smoke_test.py`, `action_dryrun.py`, `long_reply_test.py`, `judge_test.py`, `wake_gate_test.py`
- **Agents:** `agent_test.py`, `swarm_test.py`, `swarm_multi_test.py`, `swarm_stop_test.py`, `team_test.py`, `team_workspace_test.py`, `guard_test.py`, `grounding_probe.py`, `ghost_cursor_demo.py`
- **Devices and media:** `phone_chat_test.py`, `govee_probe.py`, `light_demo.py`, `blender_probe.py`, `studio_kit_test.py`, `publish_dedupe_test.py`
- `smoke_test_support.py` holds code that several of them share.
