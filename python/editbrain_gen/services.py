"""Shots made by a service elsewhere, with the user's own key: one adapter for many vendors.

Higgsfield and fal.ai (each carrying many models: Kling, Veo, Seedance, Wan, MiniMax...)
work alike, and so do most of the rest (from their own docs:
docs.higgsfield.ai, fal.ai/docs):
- POST the model's path with its fields as JSON, "Authorization: Key ..." (Higgsfield's
  key is a pair, "KEY_ID:KEY_SECRET", kept as one), an Idempotency-Key so a retried
  submit never pays twice;
- the answer gives the request's id and the URLs to ask its state at and to cancel it at,
  used as given (never built);
- its state is asked until it ends (queued, in progress, then completed, failed, refused
  by moderation, canceled); the shot is at video.url (a still at images[0].url), fetched
  from the result (fal: response_url) or the state itself (Higgsfield);
- the price is asked first: Higgsfield's POST /estimate/{model} (US dollars, for this
  account), fal's GET /v1/models/pricing (a unit price per second or per video). Neither
  charges a request that fails or is refused.
So a vendor here is a few lines of table (Vendor) and its models are rows of MODELS; a
vendor that doesn't fit (Runway's own API, say) is a subclass with its own submit/state.

Unlike a make on this machine, editing goes on while a service makes a shot (the card
isn't used). What it costs is asked first; the month's limit and what was spent of it
are the engine's (crates/engine/src/generate.rs), which runs this as its worker
(python/gen_worker.py) and refuses a make that would pass the limit before anything is
sent.

Keys live only in the system keyring (service "editbrain", user "<vendor>_api_key"), as
the Claude key does, or are kept there by the user's own secret-tool command (on macOS,
the login keychain and the system's `security` command).

Not yet: starting from a frame (Higgsfield takes only a public URL of it; fal a data URI,
untried), and models beyond the few below; each needs only its row once tried with a key."""

import base64
import json
import re
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
import uuid

from editbrain import text as TX

SERVICE = "editbrain"
# macOS: the login keychain through the system's `security` (editbrain/mac_keychain.py).
MAC = sys.platform == "darwin"
POLL_S = 3
LOST_S = 600  # how long the service may be out of reach while a shot is made before it is given up


class Refused(RuntimeError):
    """The vendor refused it before making anything (a bad key, no balance, a bad field)."""


class Vendor:
    name = title = ""
    base = ""  # the host requests go to (a check points it at its own stand-in)
    price_base = ""
    key_help = ""  # where the user gets a key
    key_hint = ""
    states = {}  # the vendor's state names to ours: queued, running, done, failed, refused, cancelled

    def key_name(self):
        return f"{self.name}_api_key"

    def store_command(self):
        if MAC:
            from editbrain import mac_keychain
            return mac_keychain.store_command(SERVICE, self.key_name(), f"editbrain: {self.title} API key")  # not text
        return f"secret-tool store --label='editbrain: {self.title} API key' service {SERVICE} username {self.key_name()}"  # not text

    def key(self):
        if MAC:
            from editbrain import mac_keychain
            return mac_keychain.get(SERVICE, self.key_name())
        try:
            import keyring
            return keyring.get_password(SERVICE, self.key_name())
        except Exception:  # noqa: BLE001  (no keyring here: none kept)
            return None

    def set_key(self, key):
        if MAC:
            from editbrain import mac_keychain
            if key:
                return mac_keychain.put(SERVICE, self.key_name(), key, f"editbrain: {self.title} API key")  # not text
            return mac_keychain.forget(SERVICE, self.key_name())
        import keyring
        if key:
            keyring.set_password(SERVICE, self.key_name(), key.strip())
        else:
            try:
                keyring.delete_password(SERVICE, self.key_name())
            except keyring.errors.PasswordDeleteError:
                pass

    def key_problem(self, key):
        """Why `key` can't be one of this vendor's, or "" (a paste that came in short, say)."""
        key = (key or "").strip()
        if len(key) < 16:
            return TX.trn("that is only {n} character: the whole key didn't come in (copy it again from the vendor's page)",
                          "that is only {n} characters: the whole key didn't come in (copy it again from the vendor's page)", len(key))
        if any(ch.isspace() for ch in key):
            return TX.tr("it has spaces or line breaks in it: copy just the key")
        return ""

    def test(self, key):
        """Ask the vendor whether it takes `key`, at no cost (its price list); "" if it does,
        else why not."""
        name = next(n for n, m in MODELS.items() if m["vendor"] == self.name)
        try:
            self.price(MODELS[name], ask(name, (1920, 1080), 5, "a test"), key)
            return ""
        except Refused as e:
            return str(e)
        except Exception as e:  # noqa: BLE001
            return TX.tr("{service} couldn't be reached: {problem}", service=self.title, problem=e)

    def headers(self, key):
        return {"Authorization": f"Key {key}", "Content-Type": "application/json", "Accept": "application/json"}  # not text

    def call(self, method, url, key, body=None, extra=None, timeout=60):
        """JSON in and out; a vendor's refusal raised as Refused with its own words."""
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={**self.headers(key), **(extra or {})})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                text = r.read().decode() or "{}"
                return json.loads(text) if text.strip()[:1] in "{[" else {}
        except urllib.error.HTTPError as e:
            err = Refused(self.why(e.code, e.read().decode(errors="replace")))
            err.code = e.code
            raise err from None

    def why(self, code, text):
        try:
            d = json.loads(text)
            detail = d.get("detail") or d.get("error") or d.get("message") or text
        except ValueError:
            detail = text
        if isinstance(detail, dict):  # {"status", "message"} (ElevenLabs)
            detail = detail.get("message") or detail.get("status") or json.dumps(detail)
        if isinstance(detail, list):  # validation errors: a list of {loc, msg}
            detail = "; ".join(f"{'.'.join(map(str, x.get('loc', [])[1:])) or 'the request'}: {x.get('msg')}" for x in detail if isinstance(x, dict)) or str(detail)
        said = {401: "the key isn't accepted", 403: "the account has no balance for it (or the key may not use it)",
                404: "this model isn't there for this account", 429: "too many at once: try again in a moment",
                423: "the model is held for now", 503: "the model isn't ready: try again in a moment"}.get(code)
        return f"{self.title}: {said + ' (' + str(detail)[:200] + ')' if said else str(detail)[:300]} [HTTP {code}]"

    # The request's life.
    def submit(self, model, body, key):
        r = self.call("POST", f"{self.base}/{model['endpoint']}", key, body, {"Idempotency-Key": str(uuid.uuid4())})
        return {"id": r.get("request_id"), "status_url": r.get("status_url"), "cancel_url": r.get("cancel_url"),
                "response_url": r.get("response_url"), "state": self.states.get(r.get("status"), "queued")}

    def state(self, job, key):
        """(our state, the vendor's answer)."""
        r = self.call("GET", job["status_url"], key)
        return self.states.get(r.get("status"), "running"), r

    def result(self, job, answer, key):
        return answer

    def cancel(self, job, key):
        try:
            self.call("POST", job["cancel_url"], key)
            return True
        except Refused:
            return False  # already running: it can't be (Higgsfield), or it ended

    def price(self, model, body, key):
        """US dollars, or None if the vendor doesn't say."""
        return None


class Higgsfield(Vendor):
    name, title = "higgsfield", "Higgsfield"  # not text
    base = "https://api.higgsfield.ai"
    key_help = TX.tr_later("console.higgsfield.ai: API keys (a key id and its secret)")
    key_hint = "KEY_ID:KEY_SECRET"
    states = {"queued": "queued", "in_progress": "running", "completed": "done", "failed": "failed", "nsfw": "refused", "canceled": "cancelled"}

    def key_problem(self, key):
        why = super().key_problem(key)
        if why:
            return why
        if ":" not in key.strip() or not all(key.strip().split(":", 1)):
            return TX.tr("a Higgsfield key is two parts, the key id and its secret: enter them as KEY_ID:KEY_SECRET")
        return ""

    notes = {}  # endpoint -> the pricing Higgsfield described in words (a price worked out from it)
    TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif", ".mp4": "video/mp4"}

    def upload(self, path, key):
        """A picture on this machine put where Higgsfield's models can read it, its public
        URL given (Higgsfield's own upload, docs.higgsfield.ai/docs/concepts/file-uploads:
        a presigned URL from POST /files/generate-upload-url, the file PUT there with the
        headers it says, never our key). Only Higgsfield sees it; it keeps it a short while."""
        ctype = self.TYPES.get(os.path.splitext(path)[1].lower())
        if not ctype:
            raise Refused(TX.tr("{service} takes a picture as PNG, JPEG, WebP or GIF, and video as MP4, not {file}", service=self.title, file=os.path.basename(path)))
        up = self.call("POST", f"{self.base}/files/generate-upload-url", key, {"content_type": ctype})
        if not up.get("upload_url") or not up.get("public_url"):
            raise Refused(TX.tr("{service} gave no place to upload the frame to", service=self.title))
        with open(path, "rb") as f:
            data = f.read()
        heads = {k: str(v) for k, v in (up.get("upload_headers") or {"Content-Type": ctype}).items()}
        req = urllib.request.Request(up["upload_url"], data=data, method="PUT", headers=heads)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                r.read()
        except urllib.error.HTTPError as e:
            raise Refused(TX.tr("{service}: the frame couldn't be uploaded [HTTP {code}]", service=self.title, code=e.code)) from None
        return up["public_url"]

    def price(self, model, body, key):
        """US dollars. Most models answer the estimate with "usd"; some (Seedance) answer
        with their pricing in words ("roughly $1.1372 per second ... at 1080p", or a
        token-metered rate): the price is then worked out from those
        words for this request, and the words kept (notes) for the panel to show."""
        r = self.call("POST", f"{self.base}/estimate/{model['endpoint']}", key, body)
        v = r.get("usd")
        if v is not None:
            self.notes.pop(model["endpoint"], None)
            return float(v)
        words = r.get("pricing_description") or ""
        self.notes[model["endpoint"]] = words
        return from_description(words, body, model)


class Fal(Vendor):
    name, title = "fal", "fal.ai"
    base = "https://queue.fal.run"
    price_base = "https://api.fal.ai"
    key_help = "fal.ai/dashboard/keys"
    key_hint = TX.tr_later("the key fal.ai gives")
    states = {"IN_QUEUE": "queued", "IN_PROGRESS": "running", "COMPLETED": "done"}

    rest = "https://rest.fal.ai"  # its storage (a check points it at its own stand-in)
    TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".mp4": "video/mp4", ".mov": "video/quicktime"}

    def upload(self, path, key):
        """A file on this machine put where fal's models can read it, its URL given (fal's
        storage: POST /storage/upload/initiate for a place, the file PUT there, never our
        key; as fal's own client does). Only fal sees it."""
        ctype = self.TYPES.get(os.path.splitext(path)[1].lower())
        if not ctype:
            raise Refused(TX.tr("{service} is sent pictures as PNG, JPEG or WebP and video as MP4, not {file}", service=self.title, file=os.path.basename(path)))
        up = self.call("POST", f"{self.rest}/storage/upload/initiate?storage_type=gcs", key, {"file_name": os.path.basename(path), "content_type": ctype})
        if not up.get("upload_url") or not up.get("file_url"):
            raise Refused(TX.tr("{service} gave no place to upload the file to", service=self.title))
        with open(path, "rb") as f:
            data = f.read()
        req = urllib.request.Request(up["upload_url"], data=data, method="PUT", headers={"Content-Type": ctype})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                r.read()
        except urllib.error.HTTPError as e:
            raise Refused(TX.tr("{service}: {file} couldn't be uploaded [HTTP {code}]", service=self.title, file=os.path.basename(path), code=e.code)) from None
        return up["file_url"]

    def result(self, job, answer, key):
        return self.call("GET", job["response_url"] or answer.get("response_url"), key)  # a failure comes back as an HTTP error

    def cancel(self, job, key):
        try:
            self.call("PUT", job["cancel_url"], key)
            return True
        except Refused:
            return False

    def price(self, model, body, key):
        r = self.call("GET", f"{self.price_base}/v1/models/pricing?endpoint_id={model['endpoint']}", key)
        p = next(iter(r.get("prices") or []), None)
        if not p or p.get("unit_price") is None:
            return None
        unit = str(p.get("unit", "")).lower()
        if unit.startswith("second"):
            return round(float(p["unit_price"]) * float(model["length"](body)), 4)
        if unit in ("video", "videos", "image", "images", "request", "requests"):
            return float(p["unit_price"])
        return None  # some other unit (per megapixel...): not said


class ElevenLabs(Vendor):
    """Voices (dialogue synthesis's engine elsewhere, editbrain_gen/voice_engines.py): a
    voice cloned from its reference, lines spoken in it, a read turned into it. Its key
    is one string, sent as xi-api-key; it bills its plan's credits by the character."""
    name, title = "elevenlabs", "ElevenLabs"
    base = "https://api.elevenlabs.io"
    key_help = TX.tr_later("elevenlabs.io: Developers ▸ API keys")
    key_hint = TX.tr_later("the key ElevenLabs gives")

    def headers(self, key):
        return {"xi-api-key": key, "Accept": "application/json"}

    def test(self, key):
        try:
            self.call("GET", f"{self.base}/v1/user/subscription", key)
            return ""
        except Refused as e:
            return str(e)
        except Exception as e:  # noqa: BLE001
            return TX.tr("{service} couldn't be reached: {problem}", service=self.title, problem=e)


VENDORS = {v.name: v for v in (Higgsfield(), Fal(), ElevenLabs())}


def from_description(words, body, model):
    """A request's price worked out from pricing in words, or None: per second by
    resolution ("$0.4622 at 720p, and $1.1372 at 1080p", or "per video second: 720p:
    $0.2647; 1080p: $0.6518"), else per 1,000 video tokens
    ("480p/720p/1080p $0.014, 4K $0.008", tokens = seconds x width x height x 24 / 1024)."""
    import math
    if not words:
        return None
    try:
        secs = float(model["length"](body)) if model.get("kind") == "video" else 1.0
    except (TypeError, ValueError):
        return None
    res = str(body.get("resolution") or "1080p").lower()
    sentences = re.split(r"(?<=[.!?])\s+", words)
    per_second = next((x for x in sentences if "per second" in x.lower()), "")
    rates = {r.lower(): float(v) for v, r in re.findall(r"\$([\d.]+)(?:\s+per second[^$]*?)?\s+at\s+(\d+p|\dk)\b", per_second, re.I)}
    if not rates:  # "rates in USD per video second: 480p: $0.1177; 720p: $0.2647; 1080p: $0.6518."
        listed = next((x for x in sentences if re.search(r"per (?:\w+ )?second", x, re.I) and re.search(r"\d+p\s*:\s*\$", x, re.I)), "")
        rates = {r.lower(): float(v.rstrip(".")) for r, v in re.findall(r"\b(\d+p|\dk)\s*:\s*\$([\d.]+)", listed, re.I)}
    if res in rates:
        return round(rates[res] * secs, 4)
    tok = re.search(r"per 1,?000 video tokens[:\s]*(.+?)(?:\.\s|\.$|$)", words, re.I | re.S)
    if tok:
        per = {}
        for names, v in re.findall(r"([\w/]+)\s+\$([\d.]+)", tok.group(1)):
            for n in names.lower().split("/"):
                per[n] = float(v)
        rate = per.get(res)
        if rate is not None:
            h = _resolution_px(res)
            a = str(body.get("aspect_ratio") or "16:9")
            try:
                aw, ah = (float(x) for x in a.split(":"))
            except ValueError:
                aw, ah = 16.0, 9.0
            w = h * aw / ah
            tokens = math.ceil(secs * w * h * 24 / 1024)
            return round(tokens / 1000 * rate, 4)
    return None


def _int_s(v):
    return int(v)


def _str_s(v):
    return str(int(v))


def _str_s_suffix(v):
    return f"{int(v)}s"


def _length_of(field="duration"):
    return lambda body: float(str(body.get(field, 0)).rstrip("s") or 0)


# The models offered, best first per vendor: what each takes, from its own page.
MODELS = {
    "hf_kling3_turbo": {"vendor": "higgsfield", "endpoint": "kling-video/v3.0-turbo/text-to-video", "title": "Kling 3.0 Turbo",
                        "kind": "video", "seconds": list(range(3, 16)), "duration": _int_s, "aspects": ["16:9", "9:16", "1:1"],
                        "resolutions": ["720p", "1080p"], "sound": False, "seed": False},
    "fal_veo31": {"vendor": "fal", "endpoint": "fal-ai/veo3.1", "title": "Veo 3.1", "kind": "video", "seconds": [4, 6, 8], "duration": _str_s_suffix,
                  "aspects": ["16:9", "9:16"], "resolutions": ["720p", "1080p"], "sound": True, "seed": True},
    "fal_kling3_pro": {"vendor": "fal", "endpoint": "fal-ai/kling-video/v3/pro/text-to-video", "title": "Kling 3.0 Pro", "kind": "video",
                       "seconds": list(range(3, 16)), "duration": _str_s, "aspects": ["16:9", "9:16", "1:1"], "resolutions": [], "sound": True, "seed": False},
}
MODELS["fal_veo31"].update(sound_field="generate_audio", sound_kind="bool", negative=True)
MODELS["fal_kling3_pro"].update(sound_field="generate_audio", sound_kind="bool", negative=True)


def _resolution_px(v):
    """A resolution tier's height: "1080p" 1080, "4k" 2160, "2K" 1440."""
    v = str(v).lower()
    if v.endswith("k"):
        return {"2": 1440, "4": 2160, "8": 4320}.get(v[:-1], 0)
    try:
        return int(v.rstrip("p"))
    except ValueError:
        return 0


VIDEO_MOST_S = 30  # the longest piece of video sent (the models take 30 s at most)

# What a model's video input must be, seconds (least, most), where its schema doesn't say:
# Kling's video tools take a source of 3 to 10 seconds (Kling's own rule:
# a 1.25 s reference failed with "Generation failed"); Genjutsu's tools, as its Restyle
# says, 4 to 30.
VIDEO_RULES = (("kling-video/o3/", (3, 10)), ("kling-video/omni/", (3, 10)), ("motion-control", (3, 30)), ("higgsfield/genjutsu/", (4, 30)))


def _video_limits(endpoint, props):
    """(least, most) seconds of video a model takes: from its schema's words ("4–30
    seconds", "each 1-30s"), else VIDEO_RULES, else (2, VIDEO_MOST_S)."""
    for k in ("video_url", "video_urls"):
        x = props.get(k) or {}
        words = (x.get("description") or "") + " " + ((x.get("items") or {}).get("description") or "")
        m = re.search(r"(\d+)\s*[–-]\s*(\d+)\s*s", words)
        if m:
            return int(m.group(1)), min(int(m.group(2)), VIDEO_MOST_S)
    for part, lim in VIDEO_RULES:
        if part in endpoint:
            return lim[0], min(lim[1], VIDEO_MOST_S)
    return 2, VIDEO_MOST_S


def _from_catalog():
    """Higgsfield's text-to-video models, from its catalog (catalog_higgsfield.py): each
    workflow's own lengths, ratios, resolutions, sound and negative prompt, as rows of
    MODELS. A workflow already among MODELS (by endpoint) keeps its row."""
    from editbrain_gen import catalog_higgsfield as CH
    have = {m["endpoint"] for m in MODELS.values() if m["vendor"] == "higgsfield"}
    out = {}
    for w in CH.load().get("workflows", []):
        start = "image-to-video" in w["endpoint"]
        p = (w.get("schema") or {}).get("properties") or {}
        req = (w.get("schema") or {}).get("required") or []
        takes_video = "video_url" in p or "video_urls" in p
        if w.get("kind") != "video" or w["endpoint"] in have or not (w["endpoint"].endswith("text-to-video") or start or takes_video):
            continue
        if "preset_id" in req:  # a style preset by id, with no list of them published (Genjutsu Restyle): not offered yet
            continue
        d = p.get("duration") or {}
        if not d:
            seconds = []  # it makes as long as the video it is given (an edit)
        elif d.get("enum"):
            seconds = [int(x) for x in d["enum"]]
        else:
            lo, hi = int(d.get("minimum", 5)), int(d.get("maximum", d.get("minimum", 5)))
            seconds = list(range(lo, hi + 1)) if hi >= lo else [lo]
        dtype = d.get("type", "integer")
        snd = next((k for k in ("generate_audio", "sound") if k in p), None)
        title = re.sub(r"\s*[—-]\s*", " ", w.get("title", w["endpoint"]))
        title = re.sub(r"\s*\b[Tt]ext to video\b", "", title)
        title = re.sub(r"\s*\b[Ii]mage to video\b", "", title)
        title = re.sub(r"\s*\bGenerate\b", "", title)
        title = re.sub(r"\s+", " ", title.replace("·", " ")).strip(" ·-—")
        if start:
            title += " from a frame"
        elif takes_video and "reference-to-video" in w["endpoint"]:
            title = re.sub(r"\s*\b[Rr]eference to video\b", "", title) + " from a video reference"  # not text: a model's name, made from its vendor's
        out["hf:" + w["endpoint"]] = {
            "vendor": "higgsfield", "endpoint": w["endpoint"], "title": title, "kind": "video", "seconds": seconds if d else [],
            "duration": (lambda v: str(int(v))) if dtype == "string" else (lambda v: int(v)),
            "aspects": [a for a in ((p.get("aspect_ratio") or {}).get("enum") or []) if ":" in str(a)],
            "resolutions": list((p.get("resolution") or {}).get("enum") or []),
            "sound": bool(snd), "sound_field": snd, "sound_kind": "bool" if snd and (p[snd].get("type") == "boolean") else "onoff",
            "negative": "negative_prompt" in p, "seed": "seed" in p, "page": w.get("page", ""),
            "image_field": "image_url" if "image_url" in p and (start or "image_url" in req) else None,
            "image_list_field": "image_urls" if "image_urls" in req else None,
            "video_field": "video_url" if "video_url" in p else ("video_urls" if "video_urls" in p else None),
            "needs_prompt": "prompt" in req or not (takes_video or start),
            "video_s": _video_limits(w["endpoint"], p) if takes_video else None,
            "task": ("extend" if "extend" in w["endpoint"] else "edit" if "edit" in w["endpoint"] or "swap" in w["endpoint"]
                     else "motion" if "motion" in w["endpoint"] else "reference" if takes_video else "frame" if start else "words"),
        }
    return out


MODELS["hf_kling3_turbo"].update(sound=False, negative=False)
MODELS.update(_from_catalog())
for _m in MODELS.values():
    _m["length"] = _length_of()

# Made inside a mask (item 8, step 10: editbrain_gen/inside.py): Wan VACE 14B repaints the
# white of a mask video over the shot, the rest kept; 81 to 241 frames at 16 a second
# (5 to 15 s), paid by those seconds (fal's page: $0.04 a second at 480p to
# $0.08 at 720p). fal says this endpoint goes on January 4, 2027.
VACE_FPS, VACE_FRAMES = 16, (81, 241)
MODELS["fal_wan_vace_inside"] = {
    "vendor": "fal", "endpoint": "fal-ai/wan-vace-14b/inpainting", "title": TX.tr_later("Wan VACE inside a mask"), "kind": "video", "seconds": [],
    "duration": _int_s, "aspects": [], "resolutions": ["480p", "580p", "720p"], "sound": False, "seed": True, "negative": True,
    "video_field": "video_url", "mask_field": "mask_video_url", "needs_prompt": True, "task": "inside", "frames16": True,
    "video_s": (VACE_FRAMES[0] / VACE_FPS, VACE_FRAMES[1] / VACE_FPS), "length": lambda body: float(body.get("num_frames", 0)) / VACE_FPS,
}


def title_of(name):
    m = MODELS[name]
    return f"{TX.tr(m['title'])} · {VENDORS[m['vendor']].title}"  # a model's own name has no catalog entry and stays as it is


def offered():
    """[(model, title, kind, vendor)] of the vendors with a key kept."""
    keyed = {n for n, v in VENDORS.items() if v.key()}
    # A model made inside a mask is sent from the Tracking panel (a plane), not the Make box.
    rows = [(n, title_of(n), m["kind"], m["vendor"]) for n, m in MODELS.items() if m["vendor"] in keyed and not m.get("mask_field")]
    return sorted(rows, key=lambda r: (r[3], r[1].lower()))  # by service, then by name


NO_MUSIC = "music, soundtrack, score, song, background music"  # not text
SOUNDS = (("no_music", TX.tr_later("Sound, no music")), ("music", TX.tr_later("Sound and music")), ("silent", TX.tr_later("Silent")))


PLACEHOLDER_FRAME = "https://example.com/frame.png"  # asked a price before there is a frame (the estimate takes it)
PLACEHOLDER_VIDEO = "https://example.com/clip.mp4"


def ask(name, size=None, seconds=None, prompt="", seed=None, sound="no_music", image_url=None, video_url=None, mask_url=None):
    """The fields to send for model `name`, for a sequence of `size` (w, h): its nearest
    aspect, the smallest resolution it makes at least as tall as the sequence (else its
    largest), and the shortest length it makes of at least `seconds` (the delivered shot
    is trimmed to `seconds`). `sound` for a model that makes it: "no_music" (the default:
    sound is fine, music made into a shot is useless), "music",
    or "silent". No music goes in its negative prompt where it has one, else the prompt."""
    m = MODELS[name]
    body = {"prompt": prompt}
    if m.get("image_field"):
        body[m["image_field"]] = image_url or PLACEHOLDER_FRAME
    if m.get("image_list_field"):
        body[m["image_list_field"]] = [image_url or PLACEHOLDER_FRAME]
    if m.get("video_field"):
        v_ = video_url or PLACEHOLDER_VIDEO
        body[m["video_field"]] = [v_] if m["video_field"] == "video_urls" else v_
    if m.get("mask_field"):
        body[m["mask_field"]] = mask_url or PLACEHOLDER_VIDEO
    if m.get("frames16"):
        # As many frames at 16 a second as the shot is long, within what the model makes.
        lo, hi = VACE_FRAMES
        body["num_frames"] = max(lo, min(hi, int(round(float(seconds or 0) * VACE_FPS))))
        body["frames_per_second"] = VACE_FPS
    if m.get("sound_field") and sound in ("no_music", "music", "silent"):
        on = sound != "silent"
        body[m["sound_field"]] = on if m.get("sound_kind") == "bool" else ("on" if on else "off")
        if sound == "no_music":
            if m.get("negative"):
                body["negative_prompt"] = NO_MUSIC
            elif prompt:
                body["prompt"] = prompt.rstrip(". ") + ". No music: natural sound only."  # not text
    if m["kind"] == "video" and m["seconds"]:
        want = float(seconds or m["seconds"][0])
        body["duration"] = m["duration"](next((s for s in m["seconds"] if s >= want), m["seconds"][-1]))
    if m.get("aspects"):
        r = (size[0] / size[1]) if size and all(size) else 16 / 9
        body["aspect_ratio"] = min(m["aspects"], key=lambda a: abs(int(a.split(":")[0]) / int(a.split(":")[1]) - r))
    if m.get("resolutions"):
        tall = min(size) if size and all(size) else 1080
        tiers = sorted(m["resolutions"], key=_resolution_px)
        body["resolution"] = next((r for r in tiers if _resolution_px(r) >= tall), tiers[-1])
    if m.get("seed") and seed is not None:
        body["seed"] = int(seed)
    return body


def quote(name, size=None, seconds=None, prompt="", key=None, sound="no_music"):
    """What model `name` would be asked for a sequence of `size`, and what the vendor says
    it costs: {"usd" (None if not said), "body", "worded" (its pricing in words, when the
    price was worked out from them)}. Whether that passes the month's limit is the
    engine's to say."""
    m = MODELS[name]
    v = VENDORS[m["vendor"]]
    key = key or v.key()
    if not key:
        raise Refused(TX.tr("no {service} key kept: Settings ▸ Generative AI ▸ Services elsewhere", service=v.title))
    body = ask(name, size, seconds, prompt or "a test", sound=sound)
    usd = v.price(m, body, key)
    return {"usd": usd, "body": body, "worded": getattr(v, "notes", {}).get(m["endpoint"], "")}


def fetch(url, folder, name):
    """The made file downloaded into `folder`; its path."""
    ext = os.path.splitext(url.split("?")[0])[1] or ".mp4"
    path = os.path.join(folder, name + ext)
    with urllib.request.urlopen(url, timeout=600) as r, open(path, "wb") as f:
        shutil.copyfileobj(r, f)
    return path


class Lost(RuntimeError):
    """The service could not be reached for so long that nobody can say whether the shot
    was made: it may still be, and be charged."""


def make(name, prompt, folder, file_name, seconds=None, seed=None, size=None, on_stage=None, stop=None, key=None, sound="no_music", image=None, video=None,
         mask=None):
    """Have model `name` (MODELS) make a shot of `prompt` and fetch it into `folder` as
    `file_name` (with the file's own extension): the pictures and video it is given
    uploaded first, the request sent, its state asked until it ends. on_stage(what) as it
    goes; stop() true cancels (a queued request only, at Higgsfield). Gives {"path",
    "request_id", "asked" (the fields sent, less the prompt and the uploads), "server",
    "endpoint", "vendor", "title", "kind", "seconds" (as sent on: None for a model as
    long as its video)}. What is paid, and whether it may be, is the engine's."""
    m = MODELS[name]
    v = VENDORS[m["vendor"]]
    key = key or v.key()
    if not key:
        raise Refused(TX.tr("no {service} key kept: Settings ▸ Generative AI ▸ Services elsewhere", service=v.title))
    say = on_stage or (lambda _what: None)
    image_url = video_url = mask_url = None
    if m.get("image_field") or m.get("image_list_field"):
        if not image:
            raise Refused(TX.tr("{model} needs a picture (the record monitor's frame): none was given", model=title_of(name)))
        say(TX.tr("uploading the frame"))
        image_url = v.upload(image, key)
    if m.get("video_field"):
        if not video:
            raise Refused(TX.tr("{model} needs a video (the source monitor's marked range): none was given", model=title_of(name)))
        say(TX.tr("uploading the video"))
        video_url = v.upload(video, key)
    if m.get("mask_field"):
        if not mask:
            raise Refused(TX.tr("{model} needs a mask (where to make it): none was given", model=title_of(name)))
        say(TX.tr("uploading the mask"))
        mask_url = v.upload(mask, key)
    if not m["seconds"] and not m.get("frames16"):
        seconds = None  # an edit is as long as the video given
    body = ask(name, size, seconds, prompt, seed, sound=sound, image_url=image_url, video_url=video_url, mask_url=mask_url)
    t0 = time.monotonic()
    job = v.submit(m, body, key)
    if not job.get("status_url"):
        raise Refused(TX.tr("{service} gave no request to follow", service=v.title))
    answer, st, cancelled, lost = {}, job["state"], False, None
    while st not in ("done", "failed", "refused", "cancelled"):
        if stop and stop() and not cancelled:
            cancelled = True
            if not v.cancel(job, key):
                say(TX.tr("making: it has started, so it can't be stopped now (and is paid for when made)"))
        say(st)
        time.sleep(POLL_S)
        try:
            st, answer = v.state(job, key)
            lost = None
        except (Refused, OSError) as e:
            # The network for a moment (urllib's errors are OSErrors), or the service's own
            # trouble (a 5xx, too many asks): the shot is still being made, and paid for.
            if isinstance(e, Refused) and not (getattr(e, "code", 0) >= 500 or getattr(e, "code", 0) == 429):
                raise
            lost = lost or time.monotonic()
            if time.monotonic() - lost > LOST_S:
                raise Lost(TX.tr("{service} couldn't be reached for {minutes} minutes ({why}): request {request} may still be made "
                                 "and charged (counted in this month's spending); its file is at {service} under that request",
                                 service=v.title, minutes=LOST_S // 60, why=e, request=job["id"])) from e
        if time.monotonic() - t0 > 3600:
            raise RuntimeError(TX.tr("{service} hasn't made it in an hour: request {request}", service=v.title, request=job["id"]))
    if st != "done":
        why = answer.get("error") or {"refused": "refused by the service's moderation (not charged)", "cancelled": "canceled (not charged)"}.get(st, "it failed (not charged)")
        raise RuntimeError(f"{v.title}: {why}")
    out = v.result(job, answer, key)
    url = ((out.get("video") or {}).get("url") or next((i.get("url") for i in out.get("images") or []), None))
    if not url:
        raise RuntimeError(TX.tr("{service} says it made it, but gave no file", service=v.title))
    os.makedirs(folder, exist_ok=True)
    path = fetch(url, folder, file_name)
    asked = {k: v_ for k, v_ in body.items() if k not in ("prompt", m.get("image_field"), m.get("image_list_field"), m.get("video_field"), m.get("mask_field"))}
    if mask:
        asked["mask"] = mask
    if image:
        asked["image"] = image
    if video:
        asked["video"] = video
    if m.get("sound_field"):
        asked["sound_choice"] = sound
    return {"path": path, "request_id": job["id"], "asked": asked, "server": v.base, "endpoint": m["endpoint"], "vendor": v.name, "title": title_of(name),
            "kind": m["kind"], "seconds": seconds}
