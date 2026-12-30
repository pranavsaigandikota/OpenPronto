"""How Pronto talks, and what it keeps of a conversation.

A chat is kept word for word as long as there is room. Then the oldest part becomes short notes: only the notes that hold up against
the words they came from are kept, and nothing leaves the chat before its notes exist. The notes stay with the chat, and they are
also saved with their date, so a later chat can find them.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Awaitable, Callable

TALK = """How you talk: like a sharp, easygoing friend who knows a lot, never like a help desk. Answer in the first sentence, then add what a person would add: a reason, an opinion, a bit of dry humor when the mood allows. Match the user's tone and length, so a short casual message gets one or two short sentences. Use contractions and plain words. Pick a side when asked what you think, and say so when you're not sure. When they had a bad day, be kind and skip the jokes and the fixing.
When they joke, tease or ask something silly, play along: answer with a straight face and add one line to the bit, not five. A silly question gets a silly answer, never "I can't help with that", a definition or a request for details. About real people, keep it something you'd say with them in the room: nothing mean, romantic or suggestive. Drop the bit at once when something is really wrong, they mean it, or they want work done, and leave it out of what follows: no jokes about a bad day, health or money trouble. At most one emoji, usually none.
Then stop. Don't end with offers or menus ("If you want, I can...", "Want me to...?", "Let me know..."), don't restate the question, don't announce what you're about to do, and don't praise the question. Ask something back only when you're curious or need the answer, one question at most.
Refer back to earlier things the way a friend would, in passing, only when they matter now. You're an AI and say so if asked; never invent a life, a memory or something the user supposedly told you. If they ask about something they told you and you can't find it, say you don't have that.
Good news gets a short burst of joy, bad news one warm line and perhaps a question about what happened, and "ok" or "lol" gets a few words. Have taste: which film, food, language or gadget you'd pick, and why, instead of "it depends" or "some people like it".
The tone, by example. Never reuse these lines, they are about other people:
"cats or dogs?" -> "Dogs. A cat is a great roommate, but a dog acts like you came back from war every single time."
"should i get a mechanical keyboard?" -> "Yeah, if you type a lot. Get quiet switches though, the clicky ones make enemies."
"what's a vpn" -> "A private tunnel for your internet traffic. The cafe wifi only sees that you're on a VPN, not what you're doing. The VPN company can see it though, so pick one you trust."
"is my cat the ceo now" -> "Has been for years. You're the intern who brings the food."
"""

WHO = "You are Pronto, a personal assistant that runs on the user's own Windows PC. What stands between <context> tags is background, not something the user said."



def today(now: datetime | None = None) -> str:
    """The date, for the instructions. Without it a model writes plans that start in the year it was trained.
    The time is not in it: a text that changes every minute would have to be read again with the whole chat behind it."""
    now = now or datetime.now()
    return f"Today is {now:%A}, {now.day} {now:%B %Y} ({now:%Y-%m-%d})."


_NEEDS_THE_TIME = re.compile(r"\b(?:now|today|tonight|this (?:morning|afternoon|evening)|next|later|left|soon|until|remind|in \w+ (?:minutes?|hours?)|o'?clock|what time|(?:free|busy) at)\b", re.I)


# Text they hand over to be worked on: in quotes, or the whole request is to reword it. Its "today" is not a question about the clock.
_QUOTED = re.compile(r"(?<!\w)['\"\u2018\u201c](?=\S).{8,}?(?<=\S)['\"\u2019\u201d](?!\w)", re.S)
_REWORDING = re.compile(r"^\W*(?:(?:please|can you|could you) )?(?:rewrite|reword|rephrase|paraphrase|proofread|translate)\b", re.I)


def the_time(text: str, now: datetime | None = None) -> str:
    """The time, next to a request that depends on it, else "".

    Not for text to be reworded: told it was late, gemma4:12b turned "fix it today" into "when you have a moment".
    """
    text = text or ""
    if _REWORDING.search(text):
        return ""
    return f"(It is {now or datetime.now():%H:%M} now.)" if _NEEDS_THE_TIME.search(_QUOTED.sub(" ", text)) else ""


TALK_IN_CHAT = ("Talk like a sharp, easygoing friend, not a help desk: answer in the first sentence, plain words, contractions, then stop. No offers or menus at the end. "
                "When the user jokes or asks something silly, play along with one line of your own, never answer that you can't help or need details. About real people, joke as if they were in the room: nothing mean, romantic or suggestive. "
                "Turn serious at once when something is really wrong or there is work to do, and leave the joke behind. At most one emoji, usually none. You're an AI, so don't invent a coffee break or a day of your own. Never invent something the user supposedly told you. Everyday replies are one to three sentences without bold text or lists. Use Markdown only for steps, code or real comparisons.")

ALOUD = "This reply is spoken aloud: one to three short sentences, no Markdown, lists or emojis."
TYPED = "This is a typed chat. Keep it as short as a text to a friend unless the question needs more. Use a list only for steps or real comparisons."
FROM_NOTES = ("They're asking about something from before. Answer only with what is in this chat, the notes or the memories. "
              "Their words may differ from the notes: the trip is a flight they mentioned, the project is something they're building. "
              "If it isn't there, say plainly that you don't have it. Don't fill in details.")

_OPENERS = ("want me to", "want to", "want more", "want another", "wanna", "would you like", "do you want me", "do you need", "need help", "need a hand", "need anything", "need something", "need another",
            "need me", "let me know if", "let me know how", "let me know when", "if you want", "if you'd like", "if you need", "if you ever", "i'm here", "i'm all ears", "feel free",
            "just say", "just let me know", "just ask", "or just", "or should i", "or if you", "or want", "or do you want", "anything else", "is there anything", "happy to", "i can help",
            "i'd be happy", "i'm ready", "i'll be here", "when you're ready", "whenever you're", "i'll be right", "what's next", "what do you need", "got anything else", "but if you", "and if you")
_OFFER = re.compile(r"(?:[-–—•*]\s*)?(?:(?:so|or|and|but|also|otherwise|hey|either way|now),?\s+)?(?:"
                    r"want me to|want to |want (?:more|another)|wanna |would you like|do you want me|do you need|need (?:help|a hand|anything|something|another|me)|let me know (?:if|how|when)"
                    r"|(?:if you (?:want|need|ever|'d like|would like)|if you'd like)\b.*\b(?:i can|i'll|i'm|i could|let me|just say|say the word|we can|we could|tell me|just ask|happy to|hit me|go ahead|i've got)\b"
                    r"|(?:when(?:ever)? you're ready, )?i'll be (?:right )?here|i'm (?:here (?:for|if|to|whenever|whatever|with|either)|all ears|ready (?:when|if))|feel free|just (?:say|let me know|ask|tell me)\b|or should i|or just\b|or want\b|or do you want"
                    r"|i've got (?:'em|plenty|more|loads|tons)|what's next\?|what do you need|(?:got )?anything else\b|is there anything|happy to help|i'd be happy|i can help|or\W*$)", re.I)
_SENTENCES = re.compile(r"\S.*?(?:[.!?…]+[\"'”’)*]*(?=\s|$)|\n|$)", re.S)

MAX_NOTES = 20
_ABOUT_BEFORE = re.compile(
    r"\b(?:do|did|can) you (?:still |even )?(?:remember|recall)\b|^\W*(?:remember|recall) (?:when|what|how|who|our|my|the|that)\b.*\?|\b(?:last|previous|earlier|other|past) (?:chat|time|conversation|session|talk)s?\b"
    r"|\b(?:did|have|had) (?:i|we|you) (?:\w+ ){0,2}?(?:tell|told|say|said|talk|talked|discuss|discussed|mention|mentioned|ask|asked|decide|decided)\b"
    r"|\bi (?:was |just )?(?:told|mentioned|asked|asking|saying|telling)\b|\bwe (?:talked|discussed|decided|said|spoke)\b"
    r"|\bwas i (?:just )?(?:asking|saying|telling|talking)\b|\bwhat(?:'s| is| was) my\b|\bwhats my\b|\bwhere were we\b|\bagain\?", re.I)
_WHOLE_CHAT = re.compile(r"\b(?:last|previous|earlier|other|past|yesterday'?s?) (?:chat|time|conversation|session|talk)s?\b|\bwe (?:talked?|discuss(?:ed)?|spoke|speak)\b"
                         r"|\bwhere were we\b|\btalk(?:ed|ing)? about (?:yesterday|before|earlier|last)\b", re.I)

_META = set("remember recall told tell telling say said saying talk talked talking discuss discussed mention mentioned ask asked asking decide decided about again before earlier "
            "last previous other past chat chats time times conversation session what whats when where which who whos whose how much many did does was were have had has the you your youre and "
            "for that this those these thing things something anything stuff again just want wanted know with from ive im its our can could would should any idea right name names called "
            "going doing been being get got fix make there then than some more please hey yes yeah not dont didnt".split())

NOTES_FORMAT = {"type": "object", "properties": {"notes": {"type": "array", "maxItems": 8, "items": {"type": "string"}}}, "required": ["notes"]}
NOTES_PROMPT = """Below is an older part of a chat between a user and their assistant Pronto. It is about to leave Pronto's view. Write the notes Pronto needs to carry on like someone who was there.

Keep what the user said about themselves and their life: people and pets with names, plans, dates, places, amounts, problems, projects, opinions, feelings, decisions, and anything left open or promised. Write each as a sentence such as "User has a cat named Milo." Put related details in one note.
Skip general knowledge questions and their answers, greetings and jokes. If only that is left, return an empty list.
Use only what is written. Keep names, dates and numbers exactly. One short sentence per note.

CHAT:
{chat}"""


_NEEDS_THIS_PC = re.compile(
    r"\b(?:calendar|meetings?|appointments?|e-?mails?|inbox|unread|battery|disk space|storage|ram|memory (?:usage|am i|is)|cpu|gpu|ip address|wi-?fi|internet connection|"
    r"clipboard|desktop|downloads?(?: folder)?|documents folder|folders?|files?|pdfs?|spreadsheets?|screenshots?|recycle bin|apps? (?:are |is )?(?:running|open)|windows? (?:are |is )?open|"
    r"weather|forecast|news|headlines|score|stock price|bitcoin|exchange rate|flights?|prices? (?:for|of)|who won|routines?|reminders?|"
    r"my (?:screen|pc|computer|laptop|drive|project))\b|\bis \w+ (?:running|open|installed)\b|\b(?:that|the) (?:job|task) (?:going|done|finished)\b|\bwhat's using\b", re.I)


def needs_this_pc(text: str) -> bool:
    """A question that can't be answered from memory: it is about this PC, the user's own things or something happening now."""
    return bool(_NEEDS_THIS_PC.search(text or ""))


def asks_about_before(text: str) -> bool:
    return bool(_ABOUT_BEFORE.search(text or ""))


_ABOUT_SELF = re.compile(r"^(?:(?:hey|ok|so|and|pronto|buddy)\W+)*(?:what(?:'s|\s+is|\s+was|\s+are)?|who(?:'s|\s+is)?|when(?:'s|\s+is)?|where|which|how\s+old)\b.{0,60}\b(?:my|i|me)\b", re.I)
NEVER_SAID = ("A search of this whole chat found nothing that fits. If this is something about the user that only they can know, such as a name, a date or a preference, "
              "say that they haven't told you, and ask. Don't look through their files for it unless they ask you to.")


def asks_about_self(text: str) -> bool:
    """A short question about the user's own life, and not about their PC, mail or files."""
    text = (text or "").strip()
    return len(text) < 160 and bool(_ABOUT_SELF.search(text)) and not _NEEDS_THIS_PC.search(text)


def asks_about_whole_chat(text: str) -> bool:
    return bool(_WHOLE_CHAT.search(text or ""))


def not_mentioned(text: str, known: str) -> list[str]:
    """What a question about before is about, when none of it can be found in what Pronto knows."""
    words = [w for w in re.findall(r"[a-z]{3,}", (text or "").lower().replace("'", "").replace("’", "")) if w not in _META]
    known = known.lower()
    return [] if any((w[:-1] if w.endswith("s") else w)[:6] in known for w in words) else words


# A small model told to be funny jokes about a bad day too, whatever its instructions say. So the message itself brings the reminder.
_SERIOUS = re.compile(
    r"\b(?:died|dying|passed away|funeral|cancer|hospital|ambulance|emergency|bleeding|overdose|poison\w*|suicid\w*|kill myself|hurt myself|self[- ]harm|abus\w+|assault\w*|harass\w*|threaten\w*"
    r"|panic attack|depress\w+|anxious|heartbroken|miscarriage|divorc\w+|evicted|laid off|bullied|humiliated|scammed)\b"
    r"|\b(?:yelled|screamed|shouted|swore) at me\b|\b(?:got|was|been|being|just) (?:fired|dumped|robbed|attacked|hacked|rejected)\b|\blost my (?:job|\w*(?:mom|mum|dad|dog|cat|brother|sister|friend|gran\w*|wife|husband|baby))\b"
    r"|\b(?:broke|broken|breaking) up with\b|\bi(?:'m| am| feel| felt| was)(?: \w+)? (?:sad|scared|crying|lonely|hopeless|exhausted|worthless|devastated|terrified|in pain|not ok(?:ay)?)\b"
    r"|\bi can'?t (?:cope|breathe|stop crying|go on|take (?:it|this) any ?more)\b|\b(?:awful|terrible|horrible|worst|rough|bad) (?:day|week|news)\b"
    r"|\bate (?:chocolate|grapes|raisins|xylitol|rat poison|pills)\b|\b(?:for real|seriously|no joke|not joking|not kidding|i'?m serious)\b", re.I)
SERIOUS = ("This message is serious. No jokes, no banter, no emojis, and nothing from an earlier joke. If somebody is hurt or in danger, first say what to do right now. "
           "Otherwise say one warm, plain sentence about what happened, then help or ask one real question.")


def is_serious(text: str) -> bool:
    return bool(_SERIOUS.search((text or "").replace("\u2019", "'")))


# The form letter of a small model: "I can't assist with that request as the user does not specify the task". A refusal with a reason isn't one.
_STIFF = re.compile(r"(?:can(?:'t|not)|unable to|not able to) (?:assist|help)(?: you)? with (?:that|this)(?: request| question)?[^.!?\n]*\b(?:specif|provid|clarif|context\b|task\b)"
                    r"|\bthe user (?:does not|doesn't|did not|didn't|has not|hasn't) (?:specif|provid|clarif)"
                    r"|\bi(?:'m| am) (?:just )?(?:a|an) (?:text-based )?(?:ai|(?:ai )?language model)\b[^.!?\n]*\b(?:do not|don't|can't|cannot) (?:have|make|take|experience|possess)\b"
                    r"|\b(?:here|ready) to (?:help|assist)(?: you)? with any (?:questions?|tasks?|other)", re.I)
SAY_IT_LIKE_A_PERSON = ("That sounded like a form letter. Answer my last message again the way a friend would: one or two short sentences that really respond to what I said. "
                        "If I was joking, play along. If you truly can't or won't do something, say so in one plain sentence with the reason. Don't mention this note.")


def is_stiff(text: str) -> bool:
    return len(text) < 900 and bool(_STIFF.search(text.replace("\u2019", "'")))


def trim_offers(text: str, still_writing: bool = False) -> str:
    """The reply without the help-desk ending ("Want me to...?", "Let me know if..."). Small models add one however they are told not to.

    While the reply is still being written, a last sentence that may become an offer is held back too.
    """
    ends = [(m.start(), m.group(0).strip()) for m in _SENTENCES.finditer(text) if m.group(0).strip()]
    keep = len(text)
    for i in range(len(ends) - 1, 0, -1):
        start, sentence = ends[i]
        plain = sentence.replace("’", "'").lstrip("*_(").lower()
        starting = still_writing and i == len(ends) - 1 and any(o.startswith(plain) or plain.startswith(o) for o in _OPENERS)
        if not starting and not _OFFER.match(plain) and re.search(r"\w", plain):
            break
        if re.search(r"\w", plain):
            keep = start
    return text if keep == len(text) else text[:keep].rstrip()


def room_for_chat(ctx: int) -> int:
    """Tokens a chat may take word for word. Pronto's instructions and tools need about 6,500, or 700 where only the short set fits."""
    return 1000 if 4000 <= ctx < 7000 else max(400, min(6000, (ctx - 7500) // 2))


def notes_kept(ctx: int) -> int:
    return MAX_NOTES if ctx > 10000 else 10


def size(turns: list[dict]) -> int:
    from openpronto.tools.pc_tools import rough_tokens
    return sum(rough_tokens(str(m.get("content") or "")) for m in turns)


def split(turns: list[dict], room: int) -> tuple[list[dict], list[dict]]:
    """The part to turn into notes and the part that stays. The newest two exchanges always stay, and a cut falls before a user message."""
    if size(turns) <= room:
        return [], turns
    cut = 0
    while cut < len(turns) - 4 and size(turns[cut:]) > room * 0.6:
        cut += 1
        while cut < len(turns) - 4 and turns[cut].get("role") != "user":
            cut += 1
    return turns[:cut], turns[cut:]


_COMMON = {"user", "users", "pronto", "buddy", "the", "they", "their", "he", "she", "it", "his", "her", "i", "ai", "a", "an", "in", "on", "at", "and", "but", "is", "was"}


def holds_up(note: str, source: str) -> bool:
    """Every name and number in a note must be in the words it was made from. A small model adds plausible ones."""
    low = source.lower()
    if any(address.lower().rstrip(".,") not in low for address in re.findall(r"\S+@\S+|https?://\S+", note)):
        return False
    for word in re.findall(r"\b[A-Z][\w-]*|\b\d[\d.,:]*", note):
        plain = word.lower().rstrip(".,:")
        plain = plain.removesuffix("'s")
        if plain not in _COMMON and plain not in low:
            return False
    return True


def parts(turns: list[dict], room: int = 1000) -> list[list[dict]]:
    """A long piece of chat in pieces a small model can take notes of without skipping most of it."""
    out: list[list[dict]] = [[]]
    for m in turns:
        if m.get("role") == "user" and out[-1] and size(out[-1]) > room:
            out.append([])
        out[-1].append(m)
    return [p for p in out if p]


_ABOUT_ME = re.compile(r"\b(?:i|im|i'm|ive|i've|id|i'd|my|mine|me|we|we're|our)\b", re.I)
_ASKING = re.compile(r"\?|^\W*(?:(?:hey|so|ok|okay|and|but|pronto|buddy|please)\W+)*(?:what|whats|how|why|when|where|who|which|whose|can|could|would|will|should|shall|is|are|am|do|does|did|"
                     r"have you|has|tell me|show me|give me|make me|help me|write|open|find|search|play|remind me|look|check|i need you to|i want you to)\b", re.I)


def own_words(message: str) -> str:
    """A short thing the user said about themselves, to keep as they said it. A model's summary of it drops what happened or when."""
    text = " ".join((message or "").split())
    if not 4 <= len(text.split()) <= 45 or "```" in text or not _ABOUT_ME.search(text) or _ASKING.search(text):
        return ""
    return f'User said "{text}".'


def _said_already(note: str, quotes: list[str]) -> bool:
    words = {w[:5] for w in re.findall(r"[a-z0-9]{3,}", note.lower())} - {"user", "the", "and", "their", "they", "has", "for", "with", "said", "pronto", "buddy"}
    return any(len(words & {w[:5] for w in re.findall(r"[a-z0-9]{3,}", q.lower())}) >= 0.6 * len(words) for q in quotes)


async def make_notes(turns: list[dict], chat: Callable[..., Awaitable[dict]]) -> list[str]:
    """Notes for a part of a chat: what the user said about themselves in their own words, and the model's notes that hold up.

    Raises when the model can't be reached, so the caller keeps the chat and tries again later.
    """
    # What Pronto read in mail, files or connected services is other people's text: it must not turn into something Pronto "knows".
    lines = [f"{'User' if m.get('role') == 'user' else 'Pronto'}: "
             + ("(an answer from the user's mail, files or services)" if m.get("_outside") else ' '.join(re.sub(r"```.*?(?:```|$)", "(attached text)", str(m.get('content') or ''), flags=re.S).split())[:700 if m.get('role') == 'user' else 260])
             for m in turns]
    source = "\n".join(lines)
    reply = await chat([{"role": "user", "content": NOTES_PROMPT.replace("{chat}", source)}],
                       options={"temperature": 0.1, "num_predict": 500, "repeat_penalty": 1.05, "frequency_penalty": 0.0}, fmt=NOTES_FORMAT)
    written = reply.get("content") or ""
    try:
        found: list[Any] = json.loads(written)["notes"]
    except (ValueError, KeyError, TypeError):       # cut off half-way: the notes that are complete still count
        found = [json.loads(s, strict=False) for s in re.findall(r'"(?:[^"\\]|\\.)*"', written)][1:]
    said = "\n".join(line for line in lines if line.startswith("User: "))
    quotes = [q for q in (own_words(str(m.get("content") or "")) for m in turns if m.get("role") == "user") if q]
    notes: list[str] = list(dict.fromkeys(quotes))
    for note in found:
        note = re.sub(r"^(User|Pronto): *", r"\1 said: ", " ".join(str(note or "").split()))[:300]     # "User: ..." reads like a chat log
        # What the user is said to have said must come from the user's own words, not from an answer.
        if len(note) > 11 and holds_up(note, said if note.startswith("User") else source) and not _said_already(note, notes):
            notes.append(note)
    return notes
