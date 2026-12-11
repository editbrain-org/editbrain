"""The services the Assistant can talk to, their models, and each one's key.

A model is named by its id ("claude-opus-5-5", "gemini-4-carbon"); one not listed here is
named with its service before it ("openai:some-new-model"), so a model a service brings
out can be used before this list has it. The model the Assistant uses is the machine's
preference "assistant.model" (SetPreference), the first Claude model unset: the panel
sets it, and a script or another interface sets it the same way.

Each service is used with the user's own key, kept in the system keyring (Secret
Service: GNOME Keyring or KWallet; on macOS the login keychain), never in a file or
editbrain's settings; without one, the service's usual environment variable is tried.

`wire` is how the service is spoken to: "anthropic" (Claude's Messages API, through its
SDK), "responses" (the Responses API, which OpenAI and xAI give their current models'
tool calling through) or "chat" (Chat Completions as OpenAI first made it, which Gemini
answers)."""

import os
import sys

KEYRING = "editbrain"  # the keyring's service name for every key
MODEL_PREFERENCE = "assistant.model"
MAC = sys.platform == "darwin"
if MAC:
    from editbrain import mac_keychain

SERVICES = {
    "claude": {
        "name": "Claude", "wire": "anthropic", "key_name": "anthropic_api_key", "starts": "sk-ant-",
        "env": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"),
        "models": [("claude-opus-5-5", "Claude Opus 5.5"), ("claude-sonnet-5-5", "Claude Sonnet 5.5"), ("claude-haiku-5-5", "Claude Haiku 5.5")],
    },
    "openai": {
        "name": "OpenAI", "wire": "responses", "key_name": "openai_api_key", "starts": "",
        "env": ("OPENAI_API_KEY",), "base": "https://api.openai.com/v1",
        "models": [("gpt-6.3-astra", "GPT-6.3 Astra"), ("gpt-6.2-sol", "GPT-6.2 Sol"), ("gpt-6-luna", "GPT-6 Luna")],
    },
    "gemini": {
        "name": "Gemini", "wire": "chat", "key_name": "gemini_api_key", "starts": "",
        "env": ("GEMINI_API_KEY",), "base": "https://generativelanguage.googleapis.com/v1beta/openai",
        "models": [("gemini-4-carbon", "Gemini 4 Carbon"), ("gemini-4-hydrogen", "Gemini 4 Hydrogen"), ("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite")],
    },
    "grok": {
        "name": "Grok", "wire": "responses", "key_name": "xai_api_key", "starts": "",
        "env": ("XAI_API_KEY",), "base": "https://api.x.ai/v1",
        "models": [("grok-4.7", "Grok 4.7"), ("grok-4.3", "Grok 4.3")],
    },
}
DEFAULT_MODEL = SERVICES["claude"]["models"][0][0]


def models():
    """Every model offered: [(id, name, service)], Claude's first."""
    return [(mid, name, s) for s, d in SERVICES.items() for mid, name in d["models"]]


def service_of(model):
    """The service a model is of: by the list, else the name before its colon. Raises
    for one that is neither."""
    for s, d in SERVICES.items():
        if any(mid == model for mid, _ in d["models"]):
            return s
    s = str(model).split(":", 1)[0]
    if ":" in str(model) and s in SERVICES:
        return s
    raise ValueError(f"no model \"{model}\": one of {', '.join(m for m, _, _ in models())}, or a service and a model as in \"openai:model-id\" "
                     f"(services: {', '.join(SERVICES)})")


def model_id(model):
    """The id the service knows the model by: without its service's name before it."""
    s, _, rest = str(model).partition(":")
    return rest if rest and s in SERVICES else str(model)


def model_name(model):
    return next((name for mid, name, _ in models() if mid == model), model_id(model))


def label(service):
    return f"editbrain: {SERVICES[service]['name']} API key"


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
    return next((os.environ[v] for v in SERVICES[service]["env"] if os.environ.get(v)), None)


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
    return f"secret-tool store --label='{label(service)}' service {KEYRING} username {name}"


def clear_command(service="claude"):
    name = SERVICES[service]["key_name"]
    if MAC:
        return mac_keychain.clear_command(KEYRING, name)
    return f"secret-tool clear service {KEYRING} username {name}"


def key_problem(key, service):
    """Why a key typed for the service can't be it ("" when it can): only what is sure,
    since a service's keys change their form."""
    if len(key) < (40 if service == "claude" else 20):
        return f"that is only {len(key)} character{'s' if len(key) != 1 else ''}: the whole key didn't come in"
    if any(ch.isspace() for ch in key):
        return "it has spaces or line breaks in it: copy just the key"
    starts = SERVICES[service]["starts"]
    if starts and not key.startswith(starts):
        return f"a {SERVICES[service]['name']} API key starts {starts}"
    return ""
