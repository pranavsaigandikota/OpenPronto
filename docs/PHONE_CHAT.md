# Message Pronto from your phone

There are two free ways. **Telegram** is the easy one and works from anywhere. The **phone page** needs Tailscale on both devices, and no other company can read what you write.

## With Telegram

Your PC has to be on, with Pronto open.

1. In Telegram, open **@BotFather**, send `/newbot` and choose a name. It answers with a token. The bot is yours, and it's free.
2. In Pronto, open **Tools & MCP → Message Pronto from your phone**, paste the token and click **Link**.
3. Pronto shows a code. Send it to your bot within ten minutes. It works once.

Now write to your bot as you would write in the window. You can send photos too. `/stop` stops what it is doing, `/new` starts a new chat, and `/unlink` removes the phone.

**What keeps it safe**

- Pronto answers one Telegram account, in a private chat. Groups, forwarded messages and everybody else are ignored.
- It fetches messages from Telegram itself, so no port is opened on your PC.
- Looking at files and changing them asks on your phone, with buttons. Commands, mail and deleting outside your allowed folders can only be approved at the PC.
- The bot's token is encrypted with your Windows account.
- Offline mode switches it off.

**What it can't protect:** Telegram's servers carry the messages and can read them. Anyone with your unlocked phone can write as you, so use `/unlink` or the **Unlink** button if you lose it. If somebody gets the token, ask BotFather for a new one with `/revoke`.

We tested this against a stand-in for Telegram's servers, with a real model, but not yet over the real service. If something fails, please [tell us](https://github.com/pranavsaigandikota/OpenPronto/issues).

## With the phone page (Tailscale)

Text Pronto from your phone over a private Tailscale mesh. Ollama stays on `127.0.0.1` — never exposed to the public internet.

**Off by default since v0.4.1.** Pronto only takes requests from its own PC. To use your phone, turn off **Settings → Requests from this PC only** and restart Pronto.

### What you get

- Progressive web UI at `http://<tailscale-ip-or-magicdns>:8765`
- Shared-secret auth (`X-Jarvis-Token` / `Authorization: Bearer` / `?token=`)
- Chat bubbles, streaming replies, image attach both ways
- File/screenshot share as in-chat media (authenticated URL on your tailnet)
- Optional Google Drive copy when a Drive sync folder exists
- Wake-on-LAN helpers + honest cold-boot limits

### Set it up

### 1. Install Tailscale (required)

Until Tailscale runs on the PC:

- Phone chat binds to `127.0.0.1` only (local dry-run).
- Your phone cannot reach Pronto over the mesh.

**Do this:**

1. Install [Tailscale](https://tailscale.com/download) on the **PC** and on your **phone**.
2. Sign both into the **same tailnet** (same account / invite).
3. Confirm: `tailscale ip -4` on the PC prints a `100.x.y.z` address.
4. Restart Pronto. Tray → **Phone chat URL** (copies URL + token).

Optional hardening (admin console → Access controls):

```hujson
// Example: only your user/devices can talk to the PC on the chat port
{
  "acls": [
    {"action": "accept", "src": ["autogroup:member"], "dst": ["autogroup:self:*"]},
  ],
}
```

Prefer MagicDNS names (`http://your-pc-name:8765`) once enabled in the admin console.

### 2. Google Drive sharing (optional)

Without a Google Drive folder on the PC, Pronto shares files as **Tailscale chat media links** only (private to whoever has the token on your tailnet). That is enough for most “look at this screenshot” cases.

**To enable Drive copies for yourself:**

- Install [Google Drive for desktop](https://www.google.com/drive/download/) so a sync folder appears.

Drive “Anyone with the link” for **your own** files to **you** is fine. Pronto still will not email others.

### 3. Wake-on-LAN / remote power-on

**Reality check:** Tailscale cannot wake a fully powered-off PC by itself. Something already on the LAN must send a magic packet:

- Phone on the **same Wi‑Fi** running a WoL app, or
- A cheap always-on box (Raspberry Pi / mini PC) on the LAN that is also on Tailscale and runs `scripts/send_wol.ps1`, or
- Router “Wake on LAN” feature aimed at this PC’s MAC.

Use `scripts/enable_wol.ps1` or the tray’s Wake-on-LAN diagnostics to find your preferred adapter. Wired Ethernet is generally the more reliable choice for waking from a fully powered-off state.

Preferred MAC is stored in `data/wake_lan.json` (virtual WSL/Hyper-V NICs are ignored).

**You still need BIOS/UEFI:**

1. Reboot → Del / F2 / F10 into BIOS.
2. Enable **Wake on LAN** / **Wake on PCIE** / Power on by PCI-E.
3. Disable **ErP** / deep sleep if it blocks LAN wake.
4. Prefer a **wired Ethernet** cable for reliable S5 wake (many Wi‑Fi NICs will not wake from full off).

Windows side (run once as Admin):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\enable_wol.ps1
```

Preferred MAC is saved in `data/wake_lan.json`. From another on-LAN device:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\send_wol.ps1
# or: scripts\send_wol.ps1 -Mac <your-adapter-mac>
```

`POST /api/wake` on the phone chat server only works while **this** PC (or another always-on agent on the LAN) is already up — it cannot answer HTTP when the machine is cold.

## How to text Pronto

1. Start Pronto (`run_openpronto_voice.bat`).
2. Tray → **Phone chat URL** → paste into the phone browser (Safari/Chrome).
3. Enter the token (copied with the URL; also in `data/phone_chat_auth.json`).
4. Type. Replies stream live. Attach images with the 🖼 button.

Pattern after Tailscale is up:

```text
http://100.x.y.z:8765
# or MagicDNS:
http://<pc-name>:8765
```

Auth header for scripts:

```bash
curl -s -H "X-Jarvis-Token: YOUR_TOKEN" -H "Content-Type: application/json" \
  -d "{\"text\":\"ping from phone channel\"}" \
  http://127.0.0.1:8765/api/message
```

## Config (`PRONTO_` env vars)

| Var | Default | Meaning |
|-----|---------|---------|
| `PHONE_CHAT` | `1` | Enable server |
| `PHONE_CHAT_HOST` | *(auto)* | Empty = Tailscale IP, else `127.0.0.1` if Tailscale missing |
| `PHONE_CHAT_PORT` | `8765` | Listen port |
| `PHONE_CHAT_TOKEN` | *(auto file)* | Override shared secret |
| `PHONE_CHAT_ALLOW_ALL` | `0` | Bind `0.0.0.0` (still requires token; not recommended) |

## For agents / code

```python
from phone_chat import share_with_phone
share_with_phone(r"C:\path\to\screenshot.png", caption="Check this")
```

Emits bus event `phone_share` → phone UI shows the image (and Drive note if available).

## Local validation

```powershell
.venv\Scripts\python.exe scripts\phone_chat_test.py
```

Checks: server starts on localhost, bad token → 401, good token message round-trip (dry-run loopback brain if Pronto not running).

## Security notes

- Never open Ollama publicly; keep it on `127.0.0.1:11434`.
- Phone chat requires the token even on Tailscale.
- Do not set `PRONTO_PHONE_CHAT_ALLOW_ALL=1` unless you understand the exposure.
- Binding security for Pronto itself is unchanged: no send-email / no purchase.
