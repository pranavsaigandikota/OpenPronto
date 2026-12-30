"""One-click catalog of popular MCP servers, plus installing the runtime (Node.js or uv) they need."""
from __future__ import annotations

import ipaddress
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from openpronto.tools import mcp_client
from openpronto.tools import mcp_oauth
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
    env: dict = field(default_factory=dict)      # settings for a local server; "{input}" is replaced, as in args
    ask: str = ""                         # "folder", "token", "address_token", "sign_in" or "client_file": what the user must supply
    ask_label: str = ""
    setup_url: str = ""
    scopes: tuple[str, ...] = ()          # what to ask for when signing in; empty for what the server suggests
    keep: dict[str, str] = field(default_factory=dict)      # only these tools, described in Pronto's words; empty for all
    hide: tuple[str, ...] = ()            # inputs a small model does better without
    about: str = ""                       # requests this service is for; empty to always offer its tools
    trust_read_only: bool = False         # the provider marks its reading tools, so those need no click
    group: str = "Tools"                  # the heading it is shown under


GROUPS = ("Mail, calendar and files", "Notes and tasks", "Meetings", "Design and media", "Code and websites", "Home and automation", "Look things up", "Tools")
FIRST = ("gmail", "google_calendar", "google_drive", "notion", "todoist", "github")       # shown before the user searches
_GOOGLE_SETUP = "https://console.cloud.google.com/auth/overview/personal?apis=ws,wsmcp&clientType=desktop&isAgent=true"


def _site(sid: str, name: str, blurb: str, glyph: str, url: str, group: str, about: str, scopes: tuple[str, ...] = ()) -> CatalogServer:
    """A service with its own sign-in page that lets a new app such as Pronto register itself."""
    return CatalogServer(sid, name, blurb, glyph, url=url, ask="sign_in", group=group, about=about, scopes=scopes)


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
                  ask="folder", ask_label="Git repository folder", group="Code and websites"),
    # A fixed version: it is handed the password that controls your recordings and streams.
    CatalogServer("obs", "OBS Studio", "Switch scenes, mute sources, start and stop recording or streaming.", "play",
                  "npx", ("-y", "obs-mcp@1.1.0"), env={"OBS_WEBSOCKET_PASSWORD": "{input}"},
                  ask="token", ask_label="OBS WebSocket password (in OBS: Tools, WebSocket Server Settings)",
                  setup_url="https://github.com/royshil/obs-mcp", group="Design and media",
                  about=r"\bobs\b|\bscenes?\b|\brecording\b|\blive ?stream"),
    CatalogServer("supabase", "Supabase", "Connect a Supabase project with a scoped access token. Database SQL is read-only by default.", "database",
                  url="https://mcp.supabase.com/mcp?read_only=true", headers={"Authorization": "Bearer {input}"},
                  ask="token", ask_label="Supabase personal access token", group="Code and websites", setup_url="https://supabase.com/docs/guides/ai-tools/mcp"),
    CatalogServer("vercel", "Vercel", "Deployments, projects and logs. You sign in on Vercel's own page.", "globe",
                  url="https://mcp.vercel.com", ask="sign_in", group="Code and websites", about=r"\bvercel\b|\bdeploy|\bproduction\b|\bbuild logs?\b"),
    CatalogServer("notion", "Notion", "Search, read and write your Notion pages. You sign in on Notion's own page.", "pages",
                  url="https://mcp.notion.com/mcp", ask="sign_in", group="Notes and tasks", about=r"\bnotion\b"),
    CatalogServer("linear", "Linear", "Issues and projects in Linear. You sign in on Linear's own page.", "code",
                  url="https://mcp.linear.app/mcp", ask="sign_in", group="Notes and tasks", about=r"\blinear\b|\b(?:issue|ticket)s?\b"),
    CatalogServer("gmail", "Gmail", "Search and read your mail, sort it and write drafts. Pronto can't send: you press Send in Gmail.", "globe",
                  url="https://gmailmcp.googleapis.com/mcp/v1self", ask="client_file",
                  setup_url=_GOOGLE_SETUP, group="Mail, calendar and files",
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
    CatalogServer("google_calendar", "Google Calendar", "See your events, find free time, and add or move events. Each change asks you first.", "calendar",
                  url="https://calendarmcp.googleapis.com/mcp/v1self", ask="client_file", setup_url=_GOOGLE_SETUP, group="Mail, calendar and files",
                  scopes=("https://www.googleapis.com/auth/calendar.calendarlist.readonly", "https://www.googleapis.com/auth/calendar.events.freebusy",
                          "https://www.googleapis.com/auth/calendar.events"),
                  about=r"\b(?:calendars?|events?|meetings?|appointments?|schedules?|agenda|free time|busy|time ?blocks?|book(?:ed|ing)?|reschedule|today|tomorrow|tonight|this week|next week|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b",
                  hide=("pageToken", "colorId", "eventType", "eventTypeFilter", "guestPermissions", "workingLocationProperties", "googleMeetUrl", "attachments", "attendees", "visibility",
                        "addedAttachments", "addedAttendees", "removedAttachmentFileUrls", "notificationLevel", "overrideReminders", "useDefaultReminders"),
                  trust_read_only=True, keep={
                      "list_events": "List events between startTime and endTime, such as 2026-05-04T00:00:00 and 2026-05-05T00:00:00 for one day. Without them: the next 7 days. Use orderBy startTime.",
                      "search_events": "Find events by what they are about.",
                      "get_event": "Read one event by its eventId.",
                      "list_calendars": "List the user's calendars with their ids.",
                      "suggest_time": "Find times when everybody in attendeeEmails is free, between startTime and endTime.",
                      "create_event": "Add an event: summary, startTime and endTime as 2026-05-04T15:00:00 in the user's own time zone. Look with list_events first, so that nothing overlaps. "
                                      "Only add attendeeEmails the user gave: Google may write to them.",
                      "update_event": "Change or move an event by its eventId from list_events. Say only what changes.",
                      "respond_to_event": "Answer an invitation: responseStatus accepted, declined or tentative.",
                  }),
    CatalogServer("google_drive", "Google Drive", "Find and read files in your Drive, and add new ones. Each change asks you first.", "folder",
                  url="https://drivemcp.googleapis.com/mcp/v1self", ask="client_file", setup_url=_GOOGLE_SETUP, group="Mail, calendar and files",
                  scopes=("https://www.googleapis.com/auth/drive.readonly", "https://www.googleapis.com/auth/drive.file"),
                  about=r"\b(?:google )?drive\b|\bgoogle (?:docs?|sheets?|slides?)\b|\bshared (?:file|doc|folder)s?\b",
                  hide=("pageToken", "pregeneratedId", "includeExternalityState", "snippetVerbosity", "excludeContentSnippets", "includeRichMetadata", "addAppProperties", "base64Content", "inheritedPermissionsDisabled"),
                  trust_read_only=True, keep={
                      "search_files": "Find Drive files. query looks like: title contains 'budget', or fullText contains 'lease'. Returns names and ids.",
                      "list_recent_files": "List the files used last.",
                      "read_file_content": "Read a Drive file as text by its fileId from search_files.",
                      "create_file": "Make a new file in Drive: title and textContent. contentMimeType text/plain or text/markdown.",
                      "copy_file": "Copy a Drive file by its fileId.",
                      "trash_file": "Move a Drive file to the trash by its fileId.",
                  }),
    _site("dropbox", "Dropbox", "Find, read and share your Dropbox files.", "folder", "https://mcp.dropbox.com/mcp", "Mail, calendar and files", r"\bdropbox\b"),
    _site("todoist", "Todoist", "See, add and sort your tasks.", "pages", "https://ai.todoist.net/mcp", "Notes and tasks", r"\btodoist\b|\b(?:tasks?|to-?dos?|due|overdue|priorit\w+)\b"),
    _site("ticktick", "TickTick", "See, add and finish your tasks.", "pages", "https://mcp.ticktick.com", "Notes and tasks", r"\btick ?tick\b|\b(?:tasks?|to-?dos?|due|overdue)\b"),
    _site("airtable", "Airtable", "Read and change the tables in your bases.", "database", "https://mcp.airtable.com/mcp", "Notes and tasks", r"\bairtable\b"),
    _site("clickup", "ClickUp", "Tasks, lists and documents in ClickUp.", "pages", "https://mcp.clickup.com/mcp", "Notes and tasks", r"\bclick ?up\b"),
    _site("monday", "monday.com", "Boards and items in monday.com.", "pages", "https://mcp.monday.com/mcp", "Notes and tasks", r"\bmonday(?:\.com| boards?| items?)"),
    _site("atlassian", "Jira and Confluence", "Tickets in Jira and pages in Confluence.", "code", "https://mcp.atlassian.com/v1/mcp", "Notes and tasks", r"\b(?:jira|confluence|atlassian)\b|\b[A-Z]{2,8}-\d+\b"),
    _site("readwise", "Readwise", "Your highlights from books and articles, and your reading list.", "study", "https://mcp2.readwise.io/mcp", "Notes and tasks",
          r"\breadwise\b|\b(?:highlights?|reading list|quotes?)\b"),
    _site("granola", "Granola", "Your meeting notes.", "mic", "https://mcp.granola.ai/mcp", "Meetings", r"\bgranola\b|\bmeetings?\b"),
    _site("fireflies", "Fireflies", "Transcripts and summaries of your meetings.", "mic", "https://api.fireflies.ai/mcp", "Meetings", r"\bfireflies\b|\b(?:meetings?|transcripts?)\b"),
    _site("calcom", "Cal.com", "Bookings and free times in Cal.com.", "calendar", "https://mcp.cal.com/mcp", "Meetings", r"\bcal\.com\b|\bbookings?\b"),
    _site("calendly", "Calendly", "Meetings people booked with you, and your booking pages.", "calendar", "https://mcp.calendly.com", "Meetings", r"\bcalendly\b|\bbookings?\b"),
    _site("canva", "Canva", "Find, make and export your Canva designs.", "pages", "https://mcp.canva.com/mcp", "Design and media", r"\bcanva\b"),
    _site("miro", "Miro", "Read and draw on your Miro boards.", "pages", "https://mcp.miro.com", "Design and media", r"\bmiro\b"),
    _site("gamma", "Gamma", "Make presentations and pages in Gamma.", "pages", "https://mcp.gamma.app/mcp", "Design and media", r"\bgamma\b"),
    _site("cloudinary", "Cloudinary", "Find and change your pictures and videos in Cloudinary.", "camera", "https://asset-management.mcp.cloudinary.com/mcp", "Design and media", r"\bcloudinary\b"),
    _site("webflow", "Webflow", "Pages and content of your Webflow sites.", "globe", "https://mcp.webflow.com/mcp", "Code and websites", r"\bwebflow\b"),
    _site("wix", "Wix", "Your Wix sites, shop and bookings.", "globe", "https://mcp.wix.com/mcp", "Code and websites", r"\bwix\b"),
    _site("netlify", "Netlify", "Your Netlify sites and deploys.", "globe", "https://netlify-mcp.netlify.app/mcp", "Code and websites", r"\bnetlify\b", ("offline_access", "read", "write")),
    _site("cloudflare", "Cloudflare logs", "Logs and errors of your Cloudflare Workers.", "globe", "https://observability.mcp.cloudflare.com/mcp", "Code and websites", r"\bcloudflare\b|\bworkers?\b"),
    _site("sentry", "Sentry", "Errors in your apps, and where they come from.", "code", "https://mcp.sentry.dev/mcp", "Code and websites", r"\bsentry\b|\b(?:crash(?:es)?|stack traces?|error reports?)\b"),
    _site("neon", "Neon", "Your Neon Postgres databases.", "database", "https://mcp.neon.tech/mcp", "Code and websites", r"\bneon\b"),
    _site("posthog", "PostHog", "Numbers about how your product is used.", "database", "https://mcp.posthog.com/mcp", "Code and websites", r"\bpost ?hog\b"),
    _site("gitlab", "GitLab", "Issues and merge requests on GitLab.", "code", "https://gitlab.com/api/v4/mcp", "Code and websites", r"\bgit ?lab\b|\bmerge requests?\b"),
    _site("zapier", "Zapier", "Reach the apps you connected in Zapier, such as Slack or Google Sheets.", "routines", "https://mcp.zapier.com/api/v1/connect", "Home and automation",
          r"\bzapier\b|\bzaps?\b"),
    _site("ifttt", "IFTTT", "Start the applets you made in IFTTT, such as lights and music.", "routines", "https://ifttt.com/mcp", "Home and automation", r"\bifttt\b|\bapplets?\b"),
    CatalogServer("home_assistant", "Home Assistant", "Lights, heating and sensors in your home. Turn on its Model Context Protocol Server integration first.", "globe",
                  url="{address}/api/mcp", headers={"Authorization": "Bearer {input}"}, ask="address_token", ask_label="Long-lived access token from your Home Assistant profile",
                  setup_url="https://www.home-assistant.io/integrations/mcp_server/", group="Home and automation",
                  about=r"\b(?:home assistant|lights?|lamps?|heating|thermostat|temperature|sensors?|blinds|switch (?:on|off)|turn (?:on|off)|scenes?|vacuum)\b"),
    CatalogServer("context7", "Library docs", "Up-to-date documentation of programming libraries. No sign-in.", "study", url="https://mcp.context7.com/mcp", group="Look things up",
                  about=r"\b(?:docs?|documentation|librar(?:y|ies)|api|sdk|framework|package|npm|pip)\b"),
    CatalogServer("microsoft_learn", "Microsoft Learn", "Microsoft's own guides for Windows, Office and Azure. No sign-in.", "study", url="https://learn.microsoft.com/api/mcp", group="Look things up",
                  about=r"\b(?:microsoft|windows|azure|office|excel|power ?(?:shell|bi|point)|\.net|c#)\b"),
    CatalogServer("deepwiki", "GitHub explained", "Asks DeepWiki how a public GitHub project works. No sign-in.", "code", url="https://mcp.deepwiki.com/mcp", group="Look things up",
                  about=r"\bgithub\b|\brepo(?:sitor(?:y|ies))?s?\b|\bdeepwiki\b"),
    CatalogServer("hugging_face", "Hugging Face", "Finds open models, datasets and papers. No sign-in.", "robot", url="https://huggingface.co/mcp", group="Look things up",
                  about=r"\bhugging ?face\b|\b(?:open|local) models?\b|\bdatasets?\b|\bpapers?\b"),
    CatalogServer("github", "GitHub", "Issues, pull requests and code on GitHub.", "code",
                  url="https://api.githubcopilot.com/mcp/", headers={"Authorization": "Bearer {input}"},
                  ask="token", ask_label="GitHub personal access token", group="Code and websites"),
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


def home_address(text: str) -> str:
    """The address of a server at home, such as "homeassistant.local:8123", as a full one without a path. Raises ValueError."""
    text = text.strip()
    parts = urlsplit(text if "://" in text else f"http://{text}")
    try:
        port = parts.port
    except ValueError:
        port = -1
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or port == -1 or not re.fullmatch(r"[\w.:-]+", parts.hostname):
        raise ValueError("That is not an address. It looks like http://homeassistant.local:8123.")
    if parts.scheme == "http" and not _at_home(parts.hostname):
        raise ValueError("Without https the token would cross the internet for anyone to read. Use the https address, or the one inside your home.")
    return f"{parts.scheme}://{parts.netloc}"


def _at_home(host: str) -> bool:
    if host == "localhost" or host.endswith((".local", ".lan", ".home.arpa", ".internal")) or "." not in host and ":" not in host:
        return True
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return False


def google_client() -> dict[str, str] | None:
    """The client file the user gave for another Google service. One is enough for Gmail, Calendar and Drive."""
    ids = {s.id for s in CATALOG if s.ask == "client_file"}
    for cfg in mcp_client.manager.list_servers():
        own = (mcp_oauth.load(cfg["id"]) or {}).get("own_client") if cfg.get("catalog") in ids else None
        if own and own[0]:
            return {"client_id": own[0], "client_secret": own[1]}
    return None


def add(server: CatalogServer, user_input: str = "", address: str = "") -> dict:
    fill = lambda s: s.replace("{input}", user_input).replace("{address}", address)  # noqa: E731
    if server.ask == "guide":
        raise ValueError("Pronto can't connect to this service yet. Open its setup guide instead.")
    if server.ask == "address_token":
        address = home_address(address)
    if server.ask in ("token", "address_token") and not user_input.strip():
        raise ValueError("An access token is required.")
    if server.ask in ("sign_in", "client_file"):
        cfg = {"transport": "http", "url": server.url, "auth": "oauth"}
    elif server.url:
        cfg = {"transport": "http", "url": fill(server.url), "headers": {k: fill(v) for k, v in server.headers.items()}}
    else:
        cfg = {"transport": "stdio", "command": server.command, "args": [fill(a) for a in server.args], "env": {k: fill(v) for k, v in server.env.items()}}
    return mcp_client.manager.add_server({"id": server.id, "name": server.name, "catalog": server.id, **cfg})
