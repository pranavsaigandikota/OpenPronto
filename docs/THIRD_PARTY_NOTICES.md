# Third-party notices

Pronto's own source code is under the [MIT License](../LICENSE). It uses the software, models and voices below, which keep their own licences.

**The installed app combines Pronto with GPL software.** PyQt6 (the window toolkit) and Piper (the voice on the processor) are under version 3 of the GNU General Public License. You can use Pronto's source files under MIT. If you hand out a package that contains those parts, follow the GPL for that package as a whole. This page is a summary, not legal advice.

`OpenProntoSetup.exe` contains Pronto's own files. Its setup downloads the packages and models from their publishers on your PC.

Checked on 2026-12-29 against the metadata of the installed packages, PyPI and the model pages. Several packages bring along libraries of their own, such as Qt, FFmpeg, OpenBLAS or libsndfile. Their notices are in each package's folder under `.venv\Lib\site-packages`.

## Always installed

| Package | Licence | Project |
| --- | --- | --- |
| PyQt6 | GPL-3.0-only (or a commercial licence from its maker) | https://www.riverbankcomputing.com/software/pyqt/ |
| PyQt6-Qt6 (Qt) | LGPL-3.0 | https://www.qt.io |
| PyQt6-sip | BSD-2-Clause | https://github.com/Python-SIP/sip |
| httpx | BSD-3-Clause | https://github.com/encode/httpx |
| truststore | MIT | https://github.com/sethmlarson/truststore |
| certifi | MPL-2.0 | https://github.com/certifi/python-certifi |
| NumPy | BSD-3-Clause | https://numpy.org |
| SciPy | BSD-3-Clause | https://scipy.org |
| PyWavelets | MIT and BSD-3-Clause | https://github.com/PyWavelets/pywt |
| psutil | BSD-3-Clause | https://github.com/giampaolo/psutil |
| Pillow | MIT-CMU | https://python-pillow.org |
| mss | MIT | https://github.com/BoboTiG/python-mss |
| ImageHash | BSD-2-Clause | https://github.com/JohannesBuchner/imagehash |
| opencv-contrib-python | Apache-2.0 | https://github.com/opencv/opencv-python |
| sounddevice | MIT | https://github.com/spatialaudio/python-sounddevice |
| PyAutoGUI | BSD-3-Clause | https://github.com/asweigart/pyautogui |
| PyMsgBox, MouseInfo (used by PyAutoGUI) | GPL-3.0-or-later, as stated in their package metadata | https://github.com/asweigart |
| PyGetWindow, PyScreeze, PyTweening (used by PyAutoGUI) | BSD-3-Clause, MIT, MIT | https://github.com/asweigart |
| pypdf | BSD-3-Clause | https://github.com/py-pdf/pypdf |
| python-docx, lxml | MIT, BSD-3-Clause | https://github.com/python-openxml/python-docx |
| pywin32 | PSF | https://github.com/mhammond/pywin32 |
| comtypes | MIT | https://github.com/enthought/comtypes |

## Optional modules

| Package | Module | Licence | Project |
| --- | --- | --- | --- |
| piper-tts | Voice | GPL-3.0-or-later | https://github.com/OHF-voice/piper1-gpl |
| faster-whisper, CTranslate2 | Voice | MIT | https://github.com/SYSTRAN/faster-whisper |
| PyAV | Voice | BSD-3-Clause | https://github.com/PyAV-Org/PyAV |
| tokenizers, huggingface-hub | Voice | Apache-2.0 | https://github.com/huggingface |
| Silero VAD | Voice | MIT | https://github.com/snakers4/silero-vad |
| openWakeWord (code) | Voice | Apache-2.0 | https://github.com/dscripka/openWakeWord |
| Resemblyzer | Voice | Apache-2.0 | https://github.com/resemble-ai/Resemblyzer |
| webrtcvad | Voice | MIT | https://github.com/wiseman/py-webrtcvad |
| librosa | Voice | ISC | https://librosa.org |
| scikit-learn | Voice | BSD-3-Clause | https://scikit-learn.org |
| ONNX Runtime | Voice | MIT | https://onnxruntime.ai |
| soundfile | Voice | BSD-3-Clause | https://github.com/bastibe/python-soundfile |
| PyTorch, torchaudio | Voice | BSD-3-Clause | https://pytorch.org |
| f5-tts (code) | Cloned voice | MIT | https://github.com/SWivid/F5-TTS |
| Playwright | Browser agents | Apache-2.0 | https://github.com/microsoft/playwright-python |
| uiautomation | Browser and desktop agents | Apache-2.0 | https://github.com/yinkaisheng/Python-UIAutomation-for-Windows |
| FastAPI | Phone | MIT | https://fastapi.tiangolo.com |
| Uvicorn | Phone | BSD-3-Clause | https://github.com/Kludex/uvicorn |
| python-multipart | Phone | Apache-2.0 | https://github.com/Kludex/python-multipart |
| yt-dlp | Media | Unlicense | https://github.com/yt-dlp/yt-dlp |
| Beautiful Soup | macOS preview | MIT | https://www.crummy.com/software/BeautifulSoup/ |

## Models and voices

None of these files are in this repository, except the demo voice. Pronto or Ollama downloads them.

| Model or voice | Used for | Licence on its page |
| --- | --- | --- |
| [Qwen2.5 0.5B](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct) and [1.5B](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct), [Qwen3 4B](https://huggingface.co/Qwen/Qwen3-4B), [Qwen3-VL 8B](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct) | Chat | Apache-2.0 |
| [Qwen2.5 3B](https://huggingface.co/Qwen/Qwen2.5-3B-Instruct) and [Qwen2.5-VL 3B](https://huggingface.co/Qwen/Qwen2.5-VL-3B-Instruct) | Chat, pictures | **Qwen Research License: not for commercial use** |
| [gpt-oss 20B](https://huggingface.co/openai/gpt-oss-20b) | Chat | Apache-2.0 |
| [Gemma](https://ai.google.dev/gemma/terms), Nemotron, Granite and any other model you add | Chat | Read its page on [ollama.com](https://ollama.com/library) before you redistribute or sell anything made with it |
| [nomic-embed-text](https://huggingface.co/nomic-ai/nomic-embed-text-v1.5) | Search by meaning | Apache-2.0 |
| [faster-whisper base.en](https://huggingface.co/Systran/faster-whisper-base.en) and [distil-large-v3](https://huggingface.co/Systran/faster-distil-whisper-large-v3) | Speech recognition | MIT |
| [Piper voice "alan", medium](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_GB/alan/medium/MODEL_CARD) | Pronto's default voice | **"All rights reserved", not licensed for commercial use**, according to its model card. Set `PRONTO_PIPER_VOICE` to use another Piper voice |
| [F5-TTS weights](https://huggingface.co/SWivid/F5-TTS) | Cloned voice (optional) | **CC BY-NC 4.0: not for commercial use** |
| [Vocos](https://huggingface.co/charactr/vocos-mel-24khz) | Cloned voice (optional) | MIT |
| [openWakeWord models](https://github.com/dscripka/openWakeWord#license) | Only if you set `PRONTO_WAKE_MODEL`; Pronto normally finds the wake phrase in the recognised text | **CC BY-NC-SA 4.0: not for commercial use** |
| [Wan 2.2](https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged) | Video (separate setup) | Apache-2.0 |
| [SDPose](https://huggingface.co/Comfy-Org/SDPose) | Character replacement (separate setup) | MIT |
| [Wan 2.1 files](https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged) and [Kijai's Wan files](https://huggingface.co/Kijai/WanVideo_comfy_fp8_scaled) | Character replacement (separate setup) | Apache-2.0 |
| [Kijai's Wan add-ons](https://huggingface.co/Kijai/WanVideo_comfy) | Character replacement (separate setup) | None stated. Check before you redistribute |
| `assets/voices/pronto.wav` | Demo voice, included | Made with AI, not a recording of a real person. Terms of the generator not recorded: check before you redistribute |

## Programs that Pronto starts

Ollama (MIT), uv (MIT or Apache-2.0), Python (PSF), Node.js (MIT), FFmpeg (LGPL or GPL, depending on the build), Blender (GPL), ComfyUI (GPL-3.0), Brave or Chromium, Openjutsu (MIT; its MiniMax models have their own terms) and Tailscale are separate programs with their own terms. Pronto does not include them.

## Corrections

If something here is wrong or missing, please [open an issue](https://github.com/pranavsaigandikota/OpenPronto/issues).
