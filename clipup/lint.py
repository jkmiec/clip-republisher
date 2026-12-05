"""Copy lint (a channel style rule): no tool/model wording in titles, descriptions or tags, no clock times, title length.
The banned-terms regex is overridable with CLIPUP_BANNED_REGEX. This only governs the copy text: the platform-level AI/altered-content
disclosure flag is set separately (Dailymotion `altered_with_ai=true`; Rumble Studio toggle if the UI shows one)."""
import os, re
_DEFAULT_BAD = r"(?<![A-Za-z])(A\.?I\.?|IA|artificial intelligence|inteligencia artificial|AI-generated|chatgpt|midjourney)(?![A-Za-z])"
BAD = re.compile(os.environ.get("CLIPUP_BANNED_REGEX") or _DEFAULT_BAD, re.I)
CLOCK = re.compile(r"\b\d{1,2}:\d{2}\s*(am|pm)?\b|\bmidnight\b", re.I)

def check_text(label: str, s: str) -> list[str]:
    errs = []
    # strip URLs first (a URL may contain 'ai')
    t = re.sub(r"https?://\S+", " ", s or "")
    m = BAD.search(t)
    if m:
        errs.append(f"{label}: contains '{m.group(0)}'")
    if CLOCK.search(t):
        errs.append(f"{label}: clock time / midnight")
    return errs

def check_meta(title: str, description: str, tags: list[str], max_title=100) -> list[str]:
    errs = check_text("title", title) + check_text("description", description)
    for i, t in enumerate(tags):
        errs += check_text(f"tag[{i}]", t)
    if not title.strip():
        errs.append("title: empty")
    if len(title) > max_title:
        errs.append(f"title: {len(title)} chars > {max_title}")
    return errs
