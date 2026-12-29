#!/bin/bash
# macOS installer for OpenPronto. The Mac version is new: chat, files, web, memory, skills and routines work, while the Coder, desktop control,
# commands, the code sandbox and saved sign-ins need Windows and are switched off here.
# Double-click this file in Finder to install Ollama, Python 3.11, Pronto's dependencies,
# create /Applications/Pronto.app, and launch Pronto.
set -e

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

echo ""
echo "  OpenPronto — One-Click macOS Setup"
echo "  ================================="
echo ""

# Ollama.app brings its own "ollama" command, which is not on the PATH until the app was opened once.
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/Applications/Ollama.app/Contents/Resources:$PATH"

APP="/Applications/Pronto.app"
if [ -e "$APP" ] && [ "$(defaults read "$APP/Contents/Info" CFBundleIdentifier 2>/dev/null)" != "ai.pronto.desktop" ]; then
    echo "There is already another app called Pronto in your Applications folder. Rename or move it, then run this again."
    exit 1
fi

echo "==> Checking Ollama..."
if ! command -v ollama >/dev/null 2>&1; then
    echo "Installing Ollama..."
    if command -v brew >/dev/null 2>&1; then
        brew install --cask ollama
    else
        curl -fsSL "https://ollama.com/download/Ollama-darwin.zip" -o /tmp/Ollama-darwin.zip
        unzip -q -o /tmp/Ollama-darwin.zip -d /Applications
        rm -f /tmp/Ollama-darwin.zip
    fi
fi

# Start Ollama if not running
if ! curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
    open -a Ollama 2>/dev/null || (ollama serve >/dev/null 2>&1 &)
    for _ in $(seq 1 30); do curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1 && break; sleep 1; done
fi

echo "==> Checking Python environment manager (uv)..."
if ! command -v uv >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
fi

echo "==> Setting up Python 3.11 and Pronto dependencies..."
if [ ! -x "$ROOT/.venv/bin/python" ]; then
    uv venv "$ROOT/.venv" --python 3.11
fi
uv pip install -r "$ROOT/requirements/mac.txt" --python "$ROOT/.venv/bin/python"

echo "==> Installing local memory embeddings (nomic-embed-text)..."
ollama pull nomic-embed-text || true

echo "==> Creating /Applications/Pronto.app..."
rm -rf "$APP"          # checked above: it is the one this script made
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

cat > "$APP/Contents/Info.plist" << 'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Pronto</string>
  <key>CFBundleDisplayName</key><string>OpenPronto</string>
  <key>CFBundleIdentifier</key><string>ai.pronto.desktop</string>
  <key>CFBundleVersion</key><string>0.5.0</string>
  <key>CFBundleExecutable</key><string>Pronto</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>Pronto listens only while you talk to it. The sound stays on this Mac.</string>
  <key>NSCameraUsageDescription</key><string>Pronto uses the camera only when you switch it on. The pictures stay on this Mac.</string>
</dict>
</plist>
PLIST

cat > "$APP/Contents/MacOS/Pronto" << LAUNCHER
#!/bin/bash
export PATH="\$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/Applications/Ollama.app/Contents/Resources:\$PATH"
if ! curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
    open -a Ollama 2>/dev/null || (ollama serve >/dev/null 2>&1 &)
    sleep 2
fi
cd "$ROOT"
exec "$ROOT/.venv/bin/python" "$ROOT/main.py" --workspace
LAUNCHER
chmod +x "$APP/Contents/MacOS/Pronto"

echo "==> Launching Pronto..."
open "$APP"
echo ""
echo "Done! Pronto is now in your Applications folder and launching."
echo "Pick your recommended model in the popup and click OK."
