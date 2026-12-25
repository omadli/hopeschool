"""Telling bots from people by the browser string.

This only catches bots that say what they are. The ones posing as a normal
browser are caught by VisitLog.is_bot staying True until the page's own script
reports back (see views.visit_seen).
"""
import re

import user_agents

# (?<!cu): CUBOT is a phone brand.
_BOT = re.compile(
    r"(?<!cu)bot|crawl|spider|slurp|compatible;|https?://|headless|phantom"
    r"|googleother|inspect|lighthouse|facebookexternal|\[ip:",
    re.I,
)
_NAME = re.compile(
    r"([\w-]*(?<!cu)(?:bot|crawler|spider)[\w-]*)|compatible;\s*([\w.-]+)", re.I
)


def is_bot(user_agent):
    """True if the string is empty, not a browser's, or names a bot."""
    # curl, python-requests, Go-http-client… do not pose as a browser at all.
    return (
        not user_agent.startswith(("Mozilla/", "Opera/"))
        or bool(_BOT.search(user_agent))
        or user_agents.parse(user_agent).is_bot
    )


def bot_name(user_agent):
    """Short name for the dashboard: "OAI-SearchBot", "curl"…"""
    found = _NAME.search(user_agent)
    if found:
        return (found[1] or found[2])[:80]
    if user_agent.startswith(("Mozilla/", "Opera/")):
        return (user_agents.parse(user_agent).browser.family or "")[:80]
    return re.split(r"[/\s]", user_agent, maxsplit=1)[0][:80]
