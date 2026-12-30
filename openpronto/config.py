"""Central configuration for Pronto.

Everything tunable lives here. Most values can be overridden with environment
variables prefixed ``PRONTO_`` (e.g. ``PRONTO_LLM_MODEL=gemma3:12b-it-qat``). ``BUDDY_`` and ``JARVIS_``, from
the project's former names, still work. Some code reads a variable under one of the names only, so each one is
copied to the others that are not set.
Runtime toggles that the HUD changes (mic, camera, ...) persist separately in
``data/settings.json`` via :mod:`core`.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

for _old, _new in (("BUDDY_", "PRONTO_"), ("PRONTO_", "JARVIS_")):
    for _name, _value in list(os.environ.items()):
        if _name.startswith(_old) and not os.environ.get(_new + _name[len(_old):]):
            os.environ[_new + _name[len(_old):]] = _value

PACKAGE = Path(__file__).resolve().parent
# With "pip install", assets/, skills/ and docs/ are inside the package. Everywhere else they are in the folder above it.
FROM_PIP = (PACKAGE / "assets").is_dir()
# The install folder, with data/ and logs/. Python's own package folder is no place for chats, so after "pip install"
# they are in the user's local app folder.
ROOT = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share") / "OpenPronto" if FROM_PIP else PACKAGE.parent
RESOURCES = PACKAGE if FROM_PIP else ROOT         # files that come with Pronto and are only read
ASSETS_DIR = RESOURCES / "assets"
# PRONTO_DATA_DIR keeps tests, benchmarks and extra profiles away from the user's own chats and settings.
DATA_DIR = Path(os.environ.get("JARVIS_DATA_DIR") or ROOT / "data").expanduser().resolve()


def side_project(name: str) -> Path:
    """The folder of an optional program Pronto works with, such as a ComfyUI set: in Documents, or up to two folders deeper."""
    documents = Path.home() / "Documents"
    try:
        return next((p for depth in ("", "*/", "*/*/") for p in documents.glob(depth + name) if p.is_dir()), documents / name)
    except OSError:
        return documents / name


def shell_folder(name: str, value: str) -> Path:
    """Where Windows shows this folder. OneDrive's backup moves Documents and the desktop out of the home folder."""
    if os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
                found = Path(os.path.expandvars(str(winreg.QueryValueEx(key, value)[0])))
            if found.is_dir():
                return found
        except OSError:
            pass
    return Path.home() / name


LOG_DIR = DATA_DIR / "logs" if os.environ.get("JARVIS_DATA_DIR") else ROOT / "logs"
for _d in (DATA_DIR, LOG_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def _env(name: str, default):
    raw = os.environ.get(f"PRONTO_{name}") or os.environ.get(f"JARVIS_{name}")      # the second is the older spelling
    if raw is None:
        return default
    if isinstance(default, bool):
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    return type(default)(raw)


# ---------------------------------------------------------------------------
# Approximate VRAM use of the full set on a 16 GB card, where everything stays loaded.
# Smaller PCs get smaller models and a CPU voice (see hw_setup.py).
#   Ollama VLM (qwen3-vl 8B Q4_K_M + vision tower, 8k ctx, q8_0 KV)  ~ 7.5-9.0 GB
#   F5-TTS v1 base + Vocos (fp16)                                     ~ 1.5-2.8 GB
#   faster-whisper distil-large-v3 (int8_float16)                     ~ 1.0-1.2 GB
#   nomic-embed-text (Ollama)                                         ~ 0.3-0.5 GB
#   Silero VAD + openWakeWord                                         CPU (onnxruntime)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LLMConfig:
    """The Ollama connection, default models and sampling settings."""
    host: str = _env("OLLAMA_HOST", "http://127.0.0.1:11434")
    # Universal lowest default that runs on virtually every PC; hw_setup benchmarks the PC
    # and suggests the fastest comfortable model that fits in VRAM (with optional thinking model).
    model: str = _env("LLM_MODEL", "qwen2.5:0.5b")
    fallback_models: tuple[str, ...] = (
        "qwen2.5:1.5b",
        "qwen2.5:3b",
        "qwen3:1.7b",
        "qwen3:4b",
        "qwen2.5vl:3b",
        "qwen3-vl:8b-instruct",
    )
    embed_model: str = _env("EMBED_MODEL", "nomic-embed-text")
    keep_alive: int = -1  # never unload
    num_ctx: int = _env("NUM_CTX", 4096)  # safe baseline; hw_setup scales by GPU VRAM (2048–12288)
    # Server-side flags; these must be set in the environment of `ollama serve`
    # (run scripts/setup_ollama.ps1 once). Listed here for documentation/diagnostics.
    server_env: dict = field(default_factory=lambda: {
        "OLLAMA_FLASH_ATTENTION": "1",
        "OLLAMA_KV_CACHE_TYPE": "q8_0",
        "OLLAMA_KEEP_ALIVE": "-1",
        "OLLAMA_MAX_LOADED_MODELS": "2",
    })
    # Generation (spoken, concise)
    temperature: float = 0.7
    top_p: float = 0.9
    repeat_penalty: float = 1.15
    frequency_penalty: float = 0.4
    max_tokens: int = _env("MAX_TOKENS", 260)
    request_timeout_s: float = 90.0


@dataclass(frozen=True)
class AntiLoopConfig:
    """Limits that keep replies from repeating and tool calls from piling up."""
    history_turns: int = 3               # recent pairs kept verbatim; older turns are compressed
    similarity_threshold: float = 0.75   # re-sample above this
    max_resamples: int = 1
    max_tool_calls_per_turn: int = 3
    tool_result_max_chars: int = 12000  # enough for read-aloud of a page/file tool result


@dataclass(frozen=True)
class PerceptionConfig:
    """Camera capture, screen tracking and background screen descriptions."""
    # Camera
    camera_index: int = _env("CAMERA_INDEX", 0)
    camera_size: tuple[int, int] = (640, 480)
    camera_jpeg_quality: int = 80
    # Screen
    screen_poll_s: float = 1.5
    screen_hash_threshold: int = 10           # phash hamming distance = "meaningful change"
    screen_capture_max_side: int = 1280       # what the VLM sees
    breadcrumb_len: int = 5
    window_dwell_s: float = 2.5               # ignore alt-tab flicker shorter than this
    # Background descriptions of the active window by the local model. Only while idle, at most this often, and off
    # unless the user turns them on: this is the default of the setting with the same name.
    ambient_enabled: bool = _env("AMBIENT", False)
    ambient_idle_s: float = 20.0
    ambient_screen_every_s: float = 75.0


@dataclass(frozen=True)
class AudioConfig:
    """Microphone, wake phrase, end-of-speech detection and speech recognition."""
    sample_rate: int = 16000
    frame_samples: int = 512                  # 32 ms, Silero VAD native frame
    input_device: int | None = None if os.environ.get("JARVIS_MIC") is None else int(os.environ["JARVIS_MIC"])
    output_device: int | None = None if os.environ.get("JARVIS_SPEAKER") is None else int(os.environ["JARVIS_SPEAKER"])
    # Wake word: say this phrase (e.g. "hey pronto") to listen. Default detection is
    # STT/phrase matching (wake_model="phrase"). Set wake_model to an openWakeWord
    # id or .onnx path (e.g. "hey_pronto") only if you have a matching trained model.
    wake_word: str = _env("WAKE_WORD", "hey pronto")
    wake_model: str = _env("WAKE_MODEL", "phrase")
    wake_threshold: float = 0.7
    follow_up_window_s: float = 0.0           # require the wake phrase again after a reply
    # VAD / endpointing — energy gate + stricter idle VAD cuts TV/other voices;
    # end_silence commits the utterance so a pause becomes a reply (not endless listen).
    vad_threshold: float = 0.7
    idle_vad_threshold: float = 0.7          # starting a wake-hunt clip needs clearer speech
    speech_rms_min: float = _env("SPEECH_RMS_MIN", 0.003)             # ignore quiet / distant voices in the room
    speech_pad_ms: int = 480
    speech_start_ms: int = 128
    early_text_ms: int = _env("EARLY_TEXT_MS", 350)                     # after this pause the text is already prepared, in case that was all
    early_text_max_s: float = _env("EARLY_TEXT_MAX_S", 16.0)              # not for longer clips; half of it while waiting for the wake phrase
    end_silence_ms: int = _env("END_SILENCE_MS", 1200)                 # allow thinking pauses before committing
    min_speech_ms: int = 280                  # discard blips shorter than this
    max_utterance_s: float = 60.0
    max_wake_utterance_s: float = 60.0         # preserve the full request after the wake word
    no_speech_timeout_s: float = 5.0
    reject_cooldown_s: float = 0.3            # after ignoring a clip, don't re-trigger on same noise
    # Barge-in while Pronto talks (no echo canceller: be stricter than normal VAD)
    barge_in_vad: float = 0.9
    barge_in_ms: int = 320
    barge_in_echo_ratio: float = 2.5          # mic RMS must exceed learned echo level * ratio
    # Off by default: on speakers the mic hears Pronto itself. Turn on (JARVIS_BARGE_IN_VOICE=1) with a headset.
    barge_in_by_voice: bool = _env("BARGE_IN_VOICE", False)
    wake_threshold_while_speaking: float = 0.8
    post_speech_deaf_s: float = 0.6           # let room echo die out before listening again
    self_echo_similarity: float = 0.6         # drop transcripts that match what Pronto just said
    # Targeted voice filter (cocktail-party): lock onto the person who says the wake word.
    voice_enroll_samples: int = 3
    voice_match_min: float = 0.75             # cosine vs enrolled speaker embedding
    voice_match_learning: float = 0.68        # looser bar while the print is still filling in
    # STT
    stt_model: str = _env("STT_MODEL", "distil-large-v3")
    stt_device: str = "cuda"
    stt_compute_type: str = "int8_float16"
    stt_cpu_model: str = _env("STT_CPU_MODEL", "base.en")   # used when the GPU can't spare VRAM for Whisper
    stt_language: str = "en"


@dataclass(frozen=True)
class VoiceConfig:
    """Speech synthesis and where voices are found."""
    engine: str = _env("TTS_ENGINE", "f5")    # "f5" | "sapi"
    voice: str = _env("VOICE", "pronto")      # default for settings.voice; assets/voices/<voice>.wav + .txt
    f5_model: str = "F5TTS_v1_Base"
    piper_voice: str = _env("PIPER_VOICE", "en_GB-alan-medium")   # light CPU voice for PCs without a strong GPU
    nfe_step: int = _env("TTS_NFE", 16)       # 16 = fast, 32 = best quality
    cfg_strength: float = 2.0
    speed: float = 1.0
    output_rate: int = 24000

    @staticmethod
    def available() -> list[str]:
        return sorted(p.stem for p in (ASSETS_DIR / "voices").glob("*.wav") if p.with_suffix(".txt").exists())

    def ref_wav(self, name: str) -> Path:
        if re.fullmatch(r"imported-[a-f0-9]{12}", name):
            imported = DATA_DIR / "voice_clips" / name / "reference.wav"
            if imported.is_file():
                return imported
        custom = ASSETS_DIR / "voice_ref.wav"
        if custom.exists():
            return custom
        path = ASSETS_DIR / "voices" / f"{name}.wav"
        return path if path.exists() else ASSETS_DIR / "voices" / f"{self.voice}.wav"


@dataclass(frozen=True)
class MemoryConfig:
    """Long-term memory: storage, and how alike two facts must be to count as the same."""
    db_path: Path = DATA_DIR / "memory.db"
    top_k: int = 3
    min_similarity: float = 0.50
    duplicate_similarity: float = 0.92
    supersede_similarity: float = 0.78
    extractor_enabled: bool = True
    categories: tuple[str, ...] = (
        "project", "tech_stack", "coding_style", "hardware", "workflow", "preference", "personal", "other",
    )


@dataclass(frozen=True)
class ActionsConfig:
    """Where tools may write and look for files, and the shell time limit."""
    shell_timeout_s: float = 25.0
    # Files Pronto may write to (reads are allowed anywhere the user can read).
    write_roots: tuple[Path, ...] = (
        Path.home() / "Documents", Path.home() / "Desktop", Path.home() / "Downloads",
        Path.home() / "source", Path.home() / "projects", Path.home() / "dev",
        shell_folder("Documents", "Personal"), shell_folder("Desktop", "Desktop"),
    )
    # Where to look for a file that is open in an editor (title only shows its name).
    project_roots: tuple[Path, ...] = (Path.home() / "Documents", Path.home() / "source", Path.home() / "projects", Path.home() / "Desktop")


@dataclass(frozen=True)
class AgentConfig:
    """Computer-use agent (computer_use.py)."""
    max_steps: int = _env("AGENT_MAX_STEPS", 40)
    web_max_steps: int = _env("AGENT_WEB_MAX_STEPS", 25)
    max_parallel_tasks: int = max(1, min(6, _env("AGENT_PARALLEL", 6)))
    max_plan_tasks: int = 12              # includes dependent writers and reviewers
    log_steps: int = 8                    # recent steps shown to the model each turn
    screenshot_max_side: int = 1280
    change_min_pixels: int = 14           # changed pixels (960x540 grayscale) that count as "the screen changed"
    glide_ms: int = 260                   # ghost-cursor travel animation
    user_busy_timeout_s: float = 15.0     # user keeps using mouse/keyboard this long -> stop the task
    prefer_accessibility_clicks: bool = _env("AGENT_UIA", True)  # click via UI Automation, real mouse untouched


@dataclass(frozen=True)
class PhoneChatConfig:
    """Phone ↔ Pronto text channel over Tailscale (see docs/PHONE_CHAT.md)."""
    enabled: bool = _env("PHONE_CHAT", True)
    # Empty host = auto-bind Tailscale IPv4 only. Set to 127.0.0.1 for local dry-run.
    host: str = _env("PHONE_CHAT_HOST", "")
    port: int = _env("PHONE_CHAT_PORT", 8765)
    # Shared secret (header X-Jarvis-Token / Authorization: Bearer). Empty = auto-generate into data/.
    token: str = _env("PHONE_CHAT_TOKEN", "")
    # Allow binding 0.0.0.0 only when explicitly set (still requires token). Prefer Tailscale IP.
    allow_all_interfaces: bool = _env("PHONE_CHAT_ALLOW_ALL", False)
    wake_udp_port: int = 9  # standard WoL


LLM = LLMConfig()
AGENT = AgentConfig()
ANTILOOP = AntiLoopConfig()
PERCEPTION = PerceptionConfig()
AUDIO = AudioConfig()
VOICE = VoiceConfig()
MEMORY = MemoryConfig()
ACTIONS = ActionsConfig()
PHONE = PhoneChatConfig()

ASSISTANT_NAME = "Pronto"


def documents_dir() -> Path:
    """Where Pronto saves reports, drafts and films. A folder made under the old name stays in use, so no file goes missing."""
    documents = shell_folder("Documents", "Personal")
    new = documents / "OpenPronto"
    old = next((p for p in (documents / "Buddy", documents / "JARVIS") if p.is_dir()), documents / "Buddy")
    return old if old.is_dir() and not new.is_dir() else new
