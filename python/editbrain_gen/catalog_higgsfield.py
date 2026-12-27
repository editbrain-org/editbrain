"""Higgsfield's models, read from its own documentation: every workflow's endpoint and
input schema, so editbrain offers all of them with their real options.

Higgsfield publishes no catalog API, and its OpenAPI spec covers a handful of endpoints;
but each model's page (docs.higgsfield.ai/docs/models/<model>/<workflow>.md) gives its
**Endpoint ID** and a **Complete JSON schema** of its inputs. This reads the category
pages, then each model's page for its workflows, then each workflow's page, and keeps
what it found in catalogs/higgsfield.json (shipped, so it works with no network) and,
refreshed, in editbrain's data folder (Settings > Generative AI > Update the model list).

    .venv/bin/python python/editbrain_gen/catalog_higgsfield.py [out.json]
"""

import json
import os
import re
import sys
import time
import urllib.request
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "editbrain_api"))
from editbrain import runtime  # noqa: E402  (the standard library only: a tool's environment has no more)
from editbrain import text as TX  # noqa: E402

DOCS = "https://docs.higgsfield.ai/docs"
CATEGORIES = {"video": f"{DOCS}/models/video-generation.md", "image": f"{DOCS}/models/image-generation.md"}
HERE = os.path.dirname(os.path.abspath(__file__))
SHIPPED = os.path.join(HERE, "catalogs", "higgsfield.json")
REFRESHED = os.path.join(runtime.data_home(), "editbrain", "catalogs", "higgsfield.json")


def get(url, tries=3):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "editbrain (model catalog)"})  # not text
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            if k == tries - 1:
                raise
            time.sleep(1 + k)
    return ""


def links(text, under):
    """The .md links in `text` under `under` (a URL prefix), each once, in order."""
    out = []
    for u in re.findall(r"\((https://docs\.higgsfield\.ai/docs/models/[^)\s]+\.md)\)", text):
        if u.startswith(under) and u not in out:
            out.append(u)
    return out


def schema_of(text):
    """A workflow page's endpoint id, title and input JSON schema (from its "Complete JSON
    schema" block), or None if it has none."""
    eid = re.search(r"\*\*Endpoint ID:\*\*\s*`([^`]+)`", text)
    if not eid:
        return None
    title = re.search(r"^#\s+(.+?)(?:\s+API)?\s*$", text, re.M)
    block = re.search(r"Complete JSON schema.*?```json[^\n]*\n(.*?)```", text, re.S)
    if not block:
        return None
    body = "\n".join(re.sub(r"^\s*>\s?", "", line) for line in block.group(1).splitlines())
    try:
        schema = json.loads(body)
    except ValueError:
        return None
    return {"endpoint": eid.group(1), "title": title.group(1).strip() if title else eid.group(1), "schema": schema}


def build(say=print):
    """Every workflow found: {"made": date, "workflows": [{"endpoint", "title", "kind",
    "model", "schema"}]}."""
    found, seen = [], set()
    for kind, url in CATEGORIES.items():
        try:
            cat = get(url)
        except Exception as e:  # noqa: BLE001
            say(TX.tr("{kind}: the category page couldn't be read ({problem})", kind=kind, problem=e))
            continue
        models = [u for u in links(cat, f"{DOCS}/models/") if u.count("/") == url.count("/")]  # a model's own page
        workflows = [u for u in links(cat, f"{DOCS}/models/") if u.count("/") == url.count("/") + 1]
        for m in models:
            try:
                workflows += links(get(m), m[:-3] + "/")
            except Exception as e:  # noqa: BLE001
                say(f"{m}: {e}")
        for w in workflows:
            if w in seen:
                continue
            seen.add(w)
            try:
                s = schema_of(get(w))
            except Exception as e:  # noqa: BLE001
                say(f"{w}: {e}")
                continue
            if s:
                s.update(kind=kind, model=w.rsplit("/models/", 1)[1].split("/")[0], page=w)
                found.append(s)
    return {"made": time.strftime("%Y-%m-%d"), "workflows": found}


def load():
    """The catalog: the refreshed one if there is one, else the one shipped."""
    for p in (REFRESHED, SHIPPED):
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            continue
    return {"made": None, "workflows": []}


def refresh(say=print):
    """Read the docs again into editbrain's data folder; how many workflows."""
    c = build(say)
    if c["workflows"]:
        os.makedirs(os.path.dirname(REFRESHED), exist_ok=True)
        with open(REFRESHED, "w", encoding="utf-8") as f:
            json.dump(c, f, indent=1)
    return len(c["workflows"])


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else SHIPPED
    c = build()
    with open(out, "w", encoding="utf-8") as f:
        json.dump(c, f, indent=1)
    kinds = {}
    for w in c["workflows"]:
        kinds.setdefault(w["kind"], []).append(w["endpoint"])
    print(f"{len(c['workflows'])} workflows: " + ", ".join(f"{k} {len(v)}" for k, v in kinds.items()))
