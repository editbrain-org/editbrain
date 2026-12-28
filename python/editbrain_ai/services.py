"""The services the Assistant can talk to, their models, and each one's key.

A model is named by its id ("claude-opus-5-5", "gemini-4-carbon"); one not listed here is
named with its service before it ("openai:some-new-model"), so a model a service brings
out can be used before this list has it. The model the Assistant uses is the machine's
preference "assistant.model" (SetPreference), the first Claude model unset: the panel
sets it, and a script or another interface sets it the same way.

Each service is used with the user's own key, kept in the system keyring (Secret
Service: GNOME Keyring or KWallet; on macOS the login keychain), never in a file or
editbrain's settings; without one, the service's usual environment variable is tried.

The models a service offers are asked of the service itself (`refresh`: its own list,
with the user's key), kept beside the cache for when it can't be asked, and the list
below is only what is shown before that: a model a service brings out is offered with
no new build. `offered` gives what is known now.

A file of the user's own adds to all this with no build either:
`<config>/editbrain/assistant-services.json`,

    {"services": {
       "mistral": {"name": "Mistral", "wire": "chat", "base": "https://api.mistral.ai/v1",
                   "key_name": "mistral_api_key", "env": ["MISTRAL_API_KEY"]},
       "ollama":  {"name": "Ollama", "wire": "chat", "base": "http://127.0.0.1:11434/v1", "key": false},
       "openai":  {"models": ["gpt-7-preview"], "skip": ["mini"]}}}

a new service (any that answers Chat Completions or the Responses API), or a change to
one here: another address, models named by hand, `only` (what a listed model's id must
start with) and `skip` (words that leave one out). `key` false is a service that needs
none, as one on this machine.

`wire` is how the service is spoken to: "anthropic" (Claude's Messages API, through its
SDK), "responses" (the Responses API, which OpenAI and xAI give their current models'
tool calling through) or "chat" (Chat Completions as OpenAI first made it, which Gemini
answers)."""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

from editbrain import runtime
from editbrain import text as TX

KEYRING = "editbrain"  # the keyring's service name for every key
MODEL_PREFERENCE = "assistant.model"
MAC = sys.platform == "darwin"
if MAC:
    from editbrain import mac_keychain

SERVICES = {  # not text (the names of products; "Local model" is marked)
    "claude": {
        "name": "Claude", "wire": "anthropic", "key_name": "anthropic_api_key", "starts": "sk-ant-",
        "env": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"), "base": "https://api.anthropic.com/v1",
        "models": [("claude-opus-5-5", "Claude Opus 5.5"), ("claude-sonnet-5-5", "Claude Sonnet 5.5"), ("claude-haiku-5-5", "Claude Haiku 5.5")],
    },
    "openai": {
        "name": "OpenAI", "wire": "responses", "key_name": "openai_api_key", "starts": "",
        "env": ("OPENAI_API_KEY",), "base": "https://api.openai.com/v1",
        "only": ("gpt-", "o1", "o3", "o4", "o5", "chatgpt-"),
        "skip": ("image", "audio", "tts", "transcribe", "realtime", "embedding", "moderation", "whisper", "dall-e", "sora", "search", "instruct", "codex", "healthcare", "live"),
        "models": [("gpt-6.3-astra", "GPT-6.3 Astra"), ("gpt-6.2-sol", "GPT-6.2 Sol"), ("gpt-6-luna", "GPT-6 Luna")],
    },
    "gemini": {
        "name": "Gemini", "wire": "chat", "key_name": "gemini_api_key", "starts": "",
        "env": ("GEMINI_API_KEY",), "base": "https://generativelanguage.googleapis.com/v1beta/openai",
        "only": ("gemini-",), "skip": ("embedding", "image", "tts", "audio", "live", "veo", "imagen", "robotics", "computer-use", "banana", "transcribe", "decision", "customtools"),
        "models": [("gemini-4-carbon", "Gemini 4 Carbon"), ("gemini-4-hydrogen", "Gemini 4 Hydrogen"), ("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite")],
    },
    "grok": {
        "name": "Grok", "wire": "responses", "key_name": "xai_api_key", "starts": "",
        "env": ("XAI_API_KEY",), "base": "https://api.x.ai/v1",
        "only": ("grok-",), "skip": ("image", "imagine", "video", "vision-only"),
        "models": [("grok-4.7", "Grok 4.7"), ("grok-4.3", "Grok 4.3")],
    },
    # A model on this machine, or on a server of the user's own: anything that answers
    # Chat Completions (Ollama, LM Studio, llama.cpp's server, vLLM). No key; its
    # address is the machine's preference "assistant.local_address", Ollama's unset;
    # its models are whatever the server lists.
    "local": {
        "name": TX.tr_later("Local model"), "wire": "chat", "key": False, "key_name": "local_api_key", "starts": "", "env": ("EDITBRAIN_LOCAL_MODEL_KEY",),
        "base": "http://127.0.0.1:11434/v1", "models": [],
    },
}
LOCAL_PREFERENCE = "assistant.local_address"
DEFAULT_MODEL = SERVICES["claude"]["models"][0][0]


BUILT_IN = tuple(SERVICES)
BUILT_MODELS = {sid: tuple(d["models"]) for sid, d in SERVICES.items()}
USER_PROBLEM = ""  # why the user's file wasn't taken, to say


def config_dir():
    return os.environ.get("EDITBRAIN_CONFIG") or os.path.join(runtime.config_home(), "editbrain")


def user_file():
    return os.path.join(config_dir(), "assistant-services.json")


def kept_file():
    """Each service's own list as last asked: what can be asked again."""
    return os.path.join(os.environ.get("EDITBRAIN_CONFIG") or os.path.join(runtime.cache_home(), "editbrain"), "assistant-models.json")


def pairs(listed):
    """Models as [(id, name)], from ids or [id, name] pairs."""
    return [(m, m) if isinstance(m, str) else (str(m[0]), str(m[1] if len(m) > 1 else m[0])) for m in listed or []]


def load_user():
    """Take the user's file over the services here. A file that can't be read, or a
    service in it that can't be used, is left out and USER_PROBLEM says why."""
    global USER_PROBLEM
    USER_PROBLEM = ""
    try:
        with open(user_file(), encoding="utf-8") as f:
            said = json.load(f).get("services") or {}
    except FileNotFoundError:
        return
    except (OSError, ValueError, AttributeError) as e:
        USER_PROBLEM = TX.tr("{file} couldn't be read: {problem}", file=user_file(), problem=e)
        return
    for sid, d in said.items():
        if not isinstance(d, dict) or ":" in sid or not sid:
            USER_PROBLEM = TX.tr("{file}: \"{service}\" isn't a service (a name without a colon, and its settings in braces)", file=user_file(), service=sid)
            continue
        d = dict(d)
        if "models" in d:
            d["models"] = pairs(d["models"])
        for k in ("env", "only", "skip"):
            if k in d:
                d[k] = tuple([d[k]] if isinstance(d[k], str) else d[k])
        if sid in SERVICES:
            if sid in BUILT_IN:
                d.pop("wire", None)  # how a service here is spoken to is not the file's to change
                d["models"] = [m for m in d.get("models", []) if m not in SERVICES[sid]["models"]] + SERVICES[sid]["models"] if "models" in d else SERVICES[sid]["models"]
            SERVICES[sid] = {**SERVICES[sid], **d}
            continue
        if d.get("wire") not in ("chat", "responses") or not str(d.get("base") or "").startswith(("http://", "https://")):
            USER_PROBLEM = TX.tr("{file}: \"{service}\" needs \"wire\" (\"chat\" or \"responses\") and \"base\" (its address)", file=user_file(), service=sid)
            continue
        SERVICES[sid] = {"name": sid.capitalize(), "key_name": f"{sid}_api_key", "starts": "", "env": (), "models": [], **d}


load_user()


def bases(engine):
    """The addresses the machine's preferences give in place of the services' own:
    {"local": ...} when "assistant.local_address" is set. With or without /v1 at its end."""
    try:
        addr = (engine.preferences(LOCAL_PREFERENCE).get(LOCAL_PREFERENCE) or "").strip().rstrip("/")
    except Exception:  # noqa: BLE001  (an engine that can't be asked: the usual address)
        addr = ""
    if not addr:
        return {}
    if "://" not in addr:
        addr = "http://" + addr
    return {"local": addr if addr.endswith("/v1") else addr + "/v1"}


def needs_key(service):
    return SERVICES[service].get("key", True) is not False


def has_key(service):
    return not needs_key(service) or bool(api_key(service) or env_key(service))


def full_id(service, mid):
    """The model's name as the preference keeps it: its id alone where this list has
    it, else its service before it."""
    return mid if any(m == mid for m, _ in SERVICES[service]["models"]) else f"{service}:{mid}"


def models():
    """Every model listed here: [(id, name, service)], Claude's first. `offered` has
    what each service says it has now."""
    return [(mid, name, s) for s, d in SERVICES.items() for mid, name in d["models"]]


def kept():
    try:
        with open(kept_file(), encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def offered(service):
    """The models to choose from, [(the preference's name for it, the name shown)]: the
    service's own list as last asked, those listed here first; before it has been
    asked, those listed here."""
    d = SERVICES[service]
    listed = list(d["models"])
    got = (kept().get(service) or {}).get("models")
    if got:
        known = dict(listed)
        # What was kept is gone through again: the words to skip may be newer than it.
        there = current([m for m, _ in pairs(got) if wanted(m, service)])
        names = dict(pairs(got))
        # Those listed here lead, in this order, while the service still has them (and
        # one named by hand in the user's file stays whatever the service says).
        lead = [m for m, _ in listed if m in there or m not in dict(BUILT_MODELS.get(service, ()))]
        # The newest first: as the service dated them when it did, by their numbers
        # when it didn't.
        rest = [m for m in there if m not in lead]
        if not (kept().get(service) or {}).get("dated"):
            rest.sort(key=newest_first, reverse=True)
        listed = [(m, known.get(m) if known.get(m, m) != m else names.get(m, m)) for m in lead + rest]
    return [(full_id(service, m), name or m) for m, name in listed]


def current(ids):
    """The ids without a dated copy of one also there (gpt-5.4-2026-03-05 beside
    gpt-5.4): the plain name is the one that follows the service's newest."""
    have = set(ids)
    return [m for m in ids if not ((d := re.fullmatch(r"(.+)-\d{4}-?\d{2}-?\d{2}", m)) and d.group(1) in have)]


def newest_first(mid):
    """A model id as a key that puts 4.10 after 4.9 and 10 after 9: its numbers as
    numbers, its words as words."""
    return [(1, int(t), "") if t.isdigit() else (0, 0, t) for t in re.findall(r"\d+|[^\d]+", mid.lower())]


def asked_at(service):
    """When the service's list was last asked (seconds, as time.time), 0 never."""
    return float((kept().get(service) or {}).get("at") or 0)


def wanted(mid, service):
    d = SERVICES[service]
    low = mid.lower()
    return (not d.get("only") or low.startswith(tuple(d["only"]))) and not any(w in low for w in d.get("skip") or ())


def list_models(service, base=None, key=None):
    """The service's own list of models, asked now: [(id, name)], only those the
    Assistant can talk to, and whether the service dated them (then the newest lead). Raises OSError (not reached, or refused) or ValueError (an
    answer that is no list)."""
    d = SERVICES[service]
    key = key or env_key(service) or (api_key(service) if needs_key(service) else None)
    if not key and needs_key(service):
        raise OSError(TX.tr("no {name} API key is kept", name=TX.tr(d['name'])))
    headers = {"Accept": "application/json"}
    if d["wire"] == "anthropic":
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
    elif key:
        headers["Authorization"] = f"Bearer {key}"  # not text
    url = (base or d["base"]).rstrip("/") + "/models" + ("?limit=1000" if d["wire"] == "anthropic" else "")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as r:
            got = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raise OSError(TX.tr("{name} answered {code} when asked for its models", name=TX.tr(d['name']), code=e.code)) from None
    except urllib.error.URLError as e:
        raise OSError(TX.tr("{name} wasn't reached: {reason}", name=TX.tr(d['name']), reason=e.reason)) from None
    rows = got.get("data") if isinstance(got, dict) else got
    if isinstance(got, dict) and rows is None:
        rows = got.get("models")
    if not isinstance(rows, list):
        raise ValueError(TX.tr("{name}'s answer was not a list of models", name=TX.tr(d['name'])))
    # Newest first where the service says when each was made (OpenAI and Grok: created;
    # Claude: created_at, a date in words, which sorts as it reads).
    when = [(row.get("created") or row.get("created_at")) if isinstance(row, dict) else None for row in rows]
    dated = bool(rows) and all(when) and len({type(w) for w in when}) == 1
    if dated:
        rows = [row for _, row in sorted(zip(when, rows), key=lambda x: x[0], reverse=True)]
    out = []
    for row in rows:
        mid = row.get("id") or row.get("name") if isinstance(row, dict) else row
        if not isinstance(mid, str) or not mid:
            continue
        mid = mid.removeprefix("models/")  # as Gemini names them
        if wanted(mid, service) and mid not in [m for m, _ in out]:
            out.append((mid, (row.get("display_name") or row.get("displayName") or mid) if isinstance(row, dict) else mid))
    return out, dated


def refresh(service, base=None):
    """Ask the service for its models and keep the answer; gives `offered(service)`.
    Raises as list_models does, leaving what was kept."""
    got, dated = list_models(service, base)
    if not got:
        raise ValueError(TX.tr("{name} listed no model the Assistant can talk to", name=TX.tr(SERVICES[service]['name'])))
    all_ = kept()
    all_[service] = {"at": time.time(), "dated": dated, "models": [list(m) for m in got]}
    path = kept_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "w", encoding="utf-8") as f:
        json.dump(all_, f)
    os.replace(path + ".part", path)
    return offered(service)


def service_of(model):
    """The service a model is of: by the list, else the name before its colon. Raises
    for one that is neither."""
    for s, d in SERVICES.items():
        if any(mid == model for mid, _ in d["models"]):
            return s
    s = str(model).split(":", 1)[0]
    if ":" in str(model) and s in SERVICES:
        return s
    raise ValueError(TX.tr("no model \"{model}\": a service and a model as in \"openai:model-id\", or one of {models} (services: {services})",
                           model=model, models=', '.join(m for m, _, _ in models()), services=', '.join(SERVICES)))


def model_id(model):
    """The id the service knows the model by: without its service's name before it."""
    s, _, rest = str(model).partition(":")
    return rest if rest and s in SERVICES else str(model)


def model_name(model):
    known = next((name for mid, name, _ in models() if mid == model), None)
    if known:
        return known
    try:
        return dict(offered(service_of(model))).get(model) or model_id(model)
    except ValueError:
        return model_id(model)


def label(service):
    return f"editbrain: {SERVICES[service]['name']} API key"  # not text


def api_key(service="claude"):
    """The user's key for the service from the keyring, or None."""
    name = SERVICES[service]["key_name"]
    if MAC:
        return mac_keychain.get(KEYRING, name)
    try:
        import keyring
        return keyring.get_password(KEYRING, name)
    except Exception:  # noqa: BLE001  (no keyring on this machine: none kept)
        return None


def env_key(service):
    """The key in the service's usual environment variable, or None."""
    return next((os.environ[v] for v in SERVICES[service].get("env", ()) if os.environ.get(v)), None)


def set_api_key(key, service="claude"):
    """Keep the service's key in the keyring; an empty one forgets it. Raises if there is no keyring."""
    name = SERVICES[service]["key_name"]
    if MAC:
        return mac_keychain.put(KEYRING, name, key, label(service)) if key else mac_keychain.forget(KEYRING, name)
    import keyring
    if key:
        keyring.set_password(KEYRING, name, key.strip())
    else:
        try:
            keyring.delete_password(KEYRING, name)
        except keyring.errors.PasswordDeleteError:
            pass


def store_command(service="claude"):
    """The system's own command that keeps the key, asking for it at its prompt, for
    anyone who would rather not type it into editbrain (secret-tool comes with libsecret:
    Arch libsecret; Mint and Debian libsecret-tools; macOS: the system's `security`)."""
    name = SERVICES[service]["key_name"]
    if MAC:
        return mac_keychain.store_command(KEYRING, name, label(service))
    return f"secret-tool store --label='{label(service)}' service {KEYRING} username {name}"  # not text


def clear_command(service="claude"):
    name = SERVICES[service]["key_name"]
    if MAC:
        return mac_keychain.clear_command(KEYRING, name)
    return f"secret-tool clear service {KEYRING} username {name}"  # not text


def key_problem(key, service):
    """Why a key typed for the service can't be it ("" when it can): only what is sure,
    since a service's keys change their form."""
    if len(key) < (40 if service == "claude" else 20):
        return TX.trn("that is only {n} character: the whole key didn't come in", "that is only {n} characters: the whole key didn't come in", len(key))
    if any(ch.isspace() for ch in key):
        return TX.tr("it has spaces or line breaks in it: copy just the key")
    starts = SERVICES[service]["starts"]
    if starts and not key.startswith(starts):
        return TX.tr("a {name} API key starts {starts}", name=TX.tr(SERVICES[service]['name']), starts=starts)
    return ""
