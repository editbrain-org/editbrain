"""The production's AI policy (docs/ai-policy.md), as the Python side holds to it.

The policy is the open project's ("editbrain.ai_policy", set only by the engine's
SetAIPolicy, which a password can lock): "none" (no synthetic generation, no Assistant),
"local" (models on this machine only: nothing sent to a service), "services" (this
machine and services, the Assistant among them). A project that never chose is
"services". Transcribing, finding speakers, lining up words and finding faces are tools,
allowed at every level; only synthetic generation and outside models count.

Every way generation starts asks here first (editbrain_gen's makes and quotes, the voice
engines, the speech worker's generating jobs, the Assistant, the connector), so the
shell, scripts and AI tools are held alike; the engine refuses made media that the
policy doesn't allow coming into the project as a backstop.
"""

from .client import Refused
from .text import tr, tr_later

LEVELS = ("none", "local", "services")
SAY = {"none": tr_later("no AI"), "local": tr_later("AI on this machine only"), "services": tr_later("AI on this machine and services")}
SHORT = {"none": tr_later("No AI"), "local": tr_later("This machine only"), "services": tr_later("This machine and services")}


class NotAllowed(Refused):
    """Refused by the production's AI policy."""


def policy(engine=None):
    """The open project's policy, {"level", "locked", "by", "at"} ("services" with no
    project open, or no engine running: nothing to hold). With no `engine`, the running
    one (EDITBRAIN_SOCKET)."""
    try:
        if engine is None:
            from .client import Engine
            engine = Engine()
        return engine.ai_policy()
    except Exception:  # noqa: BLE001 (no project, no engine)
        return {"level": "services", "locked": False, "by": "", "at": ""}


def level(engine=None):
    return policy(engine)["level"]


def why_not(engine, where, what="it"):  # engine None: the running one
    """Why `what` can't run under the policy ("" if it can): `where` "local" (a model on
    this machine) or "service" (anything sent to a service, the Assistant too)."""
    lv = level(engine)
    if lv == "services" or (lv == "local" and where == "local"):
        return ""
    if lv == "none":
        return tr("This production has no AI: {what} isn't used in it (AI ▸ AI in this production…)", what=what)
    return tr("This production keeps AI to this machine: {what} uses a service (AI ▸ AI in this production…)", what=what)


def check(engine, where, what="it"):
    """Raise NotAllowed if the policy doesn't allow `what` (see why_not)."""
    why = why_not(engine, where, what)
    if why:
        raise NotAllowed(why)


def service_or_local(url):
    """"local" for a server on this machine (127.0.0.1, localhost, ::1), else "service"."""
    from urllib.parse import urlparse
    host = (urlparse(url or "").hostname or "").lower()
    return "local" if host in ("127.0.0.1", "localhost", "::1", "") else "service"
