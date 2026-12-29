"""One-click catalog of popular MCP servers, plus installing the runtime (Node.js or uv) they need."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field

from openpronto.tools import mcp_client
from openpronto.safety import net_policy


@dataclass(frozen=True)
class CatalogServer:
    """One entry of the one-click list."""
    id: str
    name: str
    blurb: str
    glyph: str
    command: str = ""                     # npx or uvx; empty for HTTP servers
    args: tuple[str, ...] = ()            # "{input}" is replaced with what the user gives
    url: str = ""
    headers: dict = field(default_factory=dict)
    ask: str = ""                         # "folder", "token", "sign_in" or "client_file": what the user must supply
    ask_label: str = ""
    setup_url: str = ""
    scopes: tuple[str, ...] = ()          # what to ask for when signing in; empty for what the server suggests
    keep: dict[str, str] = field(default_factory=dict)      # only these tools, described in Pronto's words; empty for all
    hide: tuple[str, ...] = ()            # inputs a small model does better without
    about: str = ""                       # requests this service is for; empty to always offer its tools
    trust_read_only: bool = False         # the provider marks its reading tools, so those need no click


CATALOG: tuple[CatalogServer, ...] = (
    CatalogServer("filesystem", "Files", "Read and edit files in one folder you choose.", "folder",
                  "npx", ("-y", "@modelcontextprotocol/server-filesystem", "{input}"),
                  ask="folder", ask_label="Folder Pronto may use"),
    CatalogServer("playwright", "Browser", "Open web pages, click, type and fill forms in a real browser.", "globe",
                  "npx", ("-y", "@playwright/mcp@latest")),
    CatalogServer("memory", "Memory", "Remembers facts about you and your projects across chats.", "memory",
                  "npx", ("-y", "@modelcontextprotocol/server-memory")),
    CatalogServer("fetch", "Web fetch", "Reads any web page as clean text.", "globe",
                  "uvx", ("mcp-server-fetch",)),
    CatalogServer("time", "Time", "Current time and time-zone conversions.", "clock",
                  "uvx", ("mcp-server-time",)),
    CatalogServer("sequential_thinking", "Step-by-step thinking", "Helps smaller models plan hard problems.", "study",
                  "npx", ("-y", "@modelcontextprotocol/server-sequential-thinking")),
    CatalogServer("git", "Git", "Reads history, diffs and branches of a Git repository.", "code",
                  "uvx", ("mcp-server-git", "--repository", "{input}"),
                  ask="folder", ask_label="Git repository folder"),
    CatalogServer("supabase", "Supabase", "Connect a Supabase project with a scoped access token. Database SQL is read-only by default.", "database",
                  url="https://mcp.supabase.com/mcp?read_only=true", headers={"Authorization": "Bearer {input}"},
                  ask="token", ask_label="Supabase personal access token", setup_url="https://supabase.com/docs/guides/ai-tools/mcp"),
    CatalogServer("vercel", "Vercel", "Deployments, projects and logs. You sign in on Vercel's own page.", "globe",
                  url="https://mcp.vercel.com", ask="sign_in", about=r"\bvercel\b|\bdeploy|\bproduction\b|\bbuild logs?\b"),
    CatalogServer("notion", "Notion", "Search, read and write your Notion pages. You sign in on Notion's own page.", "pages",
                  url="https://mcp.notion.com/mcp", ask="sign_in", about=r"\bnotion\b"),
    CatalogServer("linear", "Linear", "Issues and projects in Linear. You sign in on Linear's own page.", "code",
                  url="https://mcp.linear.app/mcp", ask="sign_in", about=r"\blinear\b|\b(?:issue|ticket)s?\b"),
    CatalogServer("gmail", "Gmail", "Search and read your mail, sort it and write drafts. Pronto can't send: you press Send in Gmail.", "globe",
                  url="https://gmailmcp.googleapis.com/mcp/v1self", ask="client_file",
                  setup_url="https://console.cloud.google.com/auth/overview/personal?apis=ws,wsmcp&clientType=desktop&isAgent=true",
                  scopes=("https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/gmail.compose",
                          "https://www.googleapis.com/auth/gmail.modify"),
                  about=r"\b(?:g?mails?|e-?mails?|inbox|drafts?|newsletters?|unread|repl(?:y|ies)|senders?|subject line|wrote (?:to )?me)\b",
                  hide=("attachments", "htmlBody", "includeSignature", "pageToken", "includeTrash", "view", "messageFormat", "bcc"),
                  trust_read_only=True, keep={
                      "search_threads": "Find email threads. For a general question (what's new, who wrote, did a real person write) use the query in:inbox and look through the senders and snippets yourself. "
                                        "To find something, use one or two plain words the user gave, since every word has to match, or is:unread, from:name, newer_than:7d, has:attachment. Never make up a name or address. "
                                        "Ask for 10 or fewer with pageSize. Returns ids, senders, dates, subjects and a snippet.",
                      "get_thread": "Read a whole email conversation by its threadId from search_threads.",
                      "get_message": "Read one email by its messageId.",
                      "create_draft": "Write an email draft in Gmail for the user to check and send. to is a list of addresses, body is plain text. "
                                      "For a reply, set replyToMessageId. Leave out a name you don't know; no placeholders such as [Your Name]. Never say the email was sent.",
                      "update_draft": "Change a draft by its draftId.",
                      "list_drafts": "List the drafts in Gmail.",
                      "list_labels": "List Gmail labels with their ids.",
                      "label_thread": "Add labels to an email thread by label ids from list_labels.",
                      "unlabel_thread": "Remove labels from an email thread. Removing INBOX archives it; removing UNREAD marks it as read.",
                      "trash_thread": "Move an email thread to Trash. It can be restored for 30 days.",
                  }),
    CatalogServer("google_calendar", "Google Calendar", "Calendar access requires Google OAuth setup.", "calendar",
                  ask="guide", setup_url="https://developers.google.com/workspace/guides/configure-mcp-servers/"),
    CatalogServer("google_drive", "Google Drive", "Drive access requires Google OAuth setup.", "folder",
                  ask="guide", setup_url="https://developers.google.com/workspace/guides/configure-mcp-servers/"),
    CatalogServer("github", "GitHub", "Issues, pull requests and code on GitHub.", "code",
                  url="https://api.githubcopilot.com/mcp/", headers={"Authorization": "Bearer {input}"},
                  ask="token", ask_label="GitHub personal access token"),
)

RUNTIMES = {
    "npx": ("Node.js", "OpenJS.NodeJS.LTS", "node"),
    "uvx": ("uv", "astral-sh.uv", "uv"),
}


def installed_ids() -> set[str]:
    return {s.get("catalog", "") for s in mcp_client.manager.list_servers()}


def refresh_path() -> None:
    """Pick up PATH changes from installers that ran after Pronto started."""
    if sys.platform == "win32":
        import winreg
        parts = []
        for root, sub in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                          (winreg.HKEY_CURRENT_USER, "Environment")):
            try:
                with winreg.OpenKey(root, sub) as k:
                    parts.append(os.path.expandvars(winreg.QueryValueEx(k, "Path")[0]))
            except OSError:
                pass
        if parts:
            os.environ["PATH"] = os.pathsep.join([*parts, os.environ.get("PATH", "")])
    else:
        extra = ["/opt/homebrew/bin", "/usr/local/bin", os.path.expanduser("~/.local/bin")]
        os.environ["PATH"] = os.pathsep.join([*extra, os.environ.get("PATH", "")])


def missing_runtime(server: CatalogServer) -> str:
    """Name of the runtime this server needs that isn't installed, or ""."""
    if not server.command or shutil.which(server.command):
        return ""
    refresh_path()
    return "" if shutil.which(server.command) else RUNTIMES[server.command][0]


def install_runtime(server: CatalogServer) -> str:
    """Install Node.js or uv. Returns "" on success or an error message."""
    name, winget_id, brew_pkg = RUNTIMES[server.command]
    blocked = net_policy.refuse(f"installing {name}")
    if blocked:
        return blocked
    if sys.platform == "win32":
        cmd = ["winget", "install", "--id", winget_id, "-e", "--source", "winget", "--silent",
               "--accept-package-agreements", "--accept-source-agreements"]
    elif shutil.which("brew"):
        cmd = ["brew", "install", brew_pkg]
    else:
        return f"Install {name} first, then press Add again."
    try:
        subprocess.run(cmd, capture_output=True, timeout=900, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"Couldn't install {name}: {e}"
    refresh_path()
    mcp_client._node_has_system_ca.cache_clear()
    return "" if shutil.which(server.command) else f"{name} didn't finish installing. Restart Pronto and try again."


def add(server: CatalogServer, user_input: str = "") -> dict:
    fill = lambda s: s.replace("{input}", user_input)  # noqa: E731
    if server.ask == "guide":
        raise ValueError("Pronto can't connect to this service yet. Open its setup guide instead.")
    if server.ask == "token" and not user_input.strip():
        raise ValueError("An access token is required.")
    if server.ask in ("sign_in", "client_file"):
        cfg = {"transport": "http", "url": server.url, "auth": "oauth"}
    elif server.url:
        cfg = {"transport": "http", "url": server.url, "headers": {k: fill(v) for k, v in server.headers.items()}}
    else:
        cfg = {"transport": "stdio", "command": server.command, "args": [fill(a) for a in server.args]}
    return mcp_client.manager.add_server({"id": server.id, "name": server.name, "catalog": server.id, **cfg})
