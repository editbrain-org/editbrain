"""The services other than Claude, spoken to over plain HTTPS: no SDK of theirs is needed.

A wire takes the conversation as the Assistant keeps it (Claude's shapes: a message's
content a list of text, tool_use and tool_result blocks) and gives the reply back in the
same shapes, so the Assistant's loop is one loop whichever service answers. What a
service needs kept with its own reply (Gemini's thought signature on a tool call) rides
in the block's "extra" and goes back to that service alone.

- `chat`: Chat Completions (POST {base}/chat/completions), streamed. Gemini's.
- `responses`: the Responses API (POST {base}/responses), streamed, nothing kept by the
  service (store false): OpenAI's and xAI's, whose current models call tools only
  through it. Their reasoning comes back as items only the service can read, and a
  later call must give every item of a reply back as it came, in order: each is kept
  whole in its block's "extra", with the service it is of, and goes back to that
  service alone.
"""

import json
import urllib.error
import urllib.request

from editbrain import text as TX

TIMEOUT = 600  # seconds with nothing read: a model thinking sends nothing for a while


class WireError(Exception):
    """A service's refusal, as the Assistant says it. kind: "key" (not accepted), "busy"
    (rate limited), "away" (not reached), "credit" (none left), else "error"."""

    def __init__(self, kind, message, status=0):
        super().__init__(message)
        self.kind, self.status = kind, status


class Block(dict):
    """A reply's content block: a dict, read by attribute too as the SDK's are."""
    __getattr__ = dict.get


class Message:
    def __init__(self, content, stop_reason, why=None):
        self.content, self.stop_reason, self.why = content, stop_reason, why


def post(url, key, body):
    """The response to a streamed POST, or a WireError saying why not."""
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={**({"Authorization": f"Bearer {key}"} if key else {}), "Content-Type": "application/json", "Accept": "text/event-stream"})  # not text
    try:
        return urllib.request.urlopen(req, timeout=TIMEOUT)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            err = json.loads(raw)
            err = err[0] if isinstance(err, list) and err else err
            err = err.get("error", err) if isinstance(err, dict) else {}
            said = err.get("message") if isinstance(err, dict) else None
        except ValueError:
            said = None
        said = (said or raw or e.reason or "")[:400]
        # A key not accepted is 401 or 403, and for some services a 400 that says so.
        about_key = "api key" in said.lower() or "api_key" in said.lower()
        kind = "key" if e.code in (401, 403) or (e.code == 400 and about_key) else "credit" if e.code == 402 else "busy" if e.code == 429 else "error"
        raise WireError(kind, said, e.code) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise WireError("away", str(getattr(e, "reason", e))) from None


def events(response):
    """Each event of a server-sent stream: (its `event:` name or "", its data parsed)."""
    name, data = "", []
    with response:
        for raw in response:
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].lstrip())
            elif not line and data:
                text = "\n".join(data)
                name_, name, data = name, "", []
                if text == "[DONE]":
                    return
                try:
                    yield name_, json.loads(text)
                except ValueError:
                    continue  # a keep-alive or a comment: not an event


def text_of(content):
    return "\n".join(b.get("text", "") for b in content if b.get("type") == "text")


def image_url(block):
    src = block.get("source") or {}
    return f"data:{src.get('media_type') or 'image/png'};base64,{src.get('data', '')}"


# Chat Completions.

def chat_messages(system, messages):
    """The conversation as Chat Completions takes it. A tool's answer there is words
    alone: a picture a tool gave follows the answers in a message of the user's."""
    out = [{"role": "system", "content": system}] if system else []
    for m in messages:
        c = m["content"]
        if isinstance(c, str):
            out.append({"role": m["role"], "content": c})
        elif m["role"] == "assistant":
            calls = [{"id": b["id"], "type": "function", "function": {"name": b["name"], "arguments": json.dumps(b.get("input") or {})},
                      **({"extra_content": b["extra"]["extra_content"]} if (b.get("extra") or {}).get("extra_content") else {})}
                     for b in c if b.get("type") == "tool_use"]
            msg = {"role": "assistant", "content": text_of(c) or None}
            if calls:
                msg["tool_calls"] = calls
            if msg["content"] or calls:
                out.append(msg)
        else:
            pictures = []
            for b in c:
                if b.get("type") == "tool_result":
                    inner = b.get("content") or []
                    words = text_of(inner) or "(nothing)"
                    out.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": ("Error: " + words) if b.get("is_error") else words})  # not text
                    pictures += [x for x in inner if x.get("type") == "image"]
                elif b.get("type") == "text":
                    out.append({"role": "user", "content": b["text"]})
                elif b.get("type") == "image":
                    pictures.append(b)
            if pictures:
                out.append({"role": "user", "content": [{"type": "text", "text": "The picture the tool gave:" if len(pictures) == 1 else "The pictures the tools gave:"}]  # not text
                            + [{"type": "image_url", "image_url": {"url": image_url(p)}} for p in pictures]})
    return out


def chat_tools(tools):
    return [{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]}} for t in tools]


def chat(base, key, model, system, tools, messages, on_text, stopping, service=""):
    """One call of Chat Completions, streamed: the reply's text told as it comes."""
    body = {"model": model, "messages": chat_messages(system, messages), "tools": chat_tools(tools), "stream": True}
    said, calls, order, finish = [], {}, [], None
    for _name, ev in events(post(base.rstrip("/") + "/chat/completions", key, body)):
        if stopping():
            break
        if isinstance(ev, dict) and ev.get("error"):
            err = ev["error"]
            raise WireError("error", str(err.get("message") if isinstance(err, dict) else err)[:400])
        for choice in ev.get("choices") or []:
            delta = choice.get("delta") or {}
            if delta.get("content"):
                said.append(delta["content"])
                on_text(delta["content"])
            for n, tc in enumerate(delta.get("tool_calls") or []):
                # A call's pieces are joined by its index; a service that sends each call
                # whole, with no index, gives each its id (or its place) instead.
                at = tc.get("index")
                at = ("i", at) if at is not None else ("id", tc["id"]) if tc.get("id") else ("n", len(order) + n)
                if at not in calls:
                    calls[at] = {"id": "", "name": "", "arguments": "", "extra": {}}
                    order.append(at)
                call, fn = calls[at], tc.get("function") or {}
                call["id"] = tc.get("id") or call["id"]
                call["name"] += fn.get("name") or ""
                call["arguments"] += fn.get("arguments") or ""
                if tc.get("extra_content"):
                    call["extra"]["extra_content"] = tc["extra_content"]
            finish = choice.get("finish_reason") or finish
    content = [Block(type="text", text="".join(said))] if said else []
    for n, at in enumerate(order):
        call = calls[at]
        try:
            args = json.loads(call["arguments"]) if call["arguments"].strip() else {}
        except ValueError as e:
            raise ValueError(TX.tr("{name}'s input was not JSON: {problem}", name=call['name'], problem=e)) from None
        content.append(Block(type="tool_use", id=call["id"] or f"call_{len(messages)}_{n}", name=call["name"], input=args, **({"extra": call["extra"]} if call["extra"] else {})))
    if order:  # told by the calls themselves: not every service says "tool_calls" as it ends
        return Message(content, "tool_use")
    return Message(content, {"length": "max_tokens", "content_filter": "refusal"}.get(finish, "end_turn"))


# The Responses API.

def responses_input(messages, service):
    """The conversation as the Responses API takes it: a reply this service gave, item
    for item as it came (its reasoning with it); anything else, in the API's plain
    shapes. A tool's answer is words; a picture it gave follows in a message of the
    user's (xAI's tool answers are documented as words alone)."""
    out = []
    for m in messages:
        c = m["content"]
        if isinstance(c, str):
            out.append({"role": m["role"], "content": c})
        elif m["role"] == "assistant":
            for b in c:
                kept = b.get("extra") or {}
                if kept.get("item") is not None and kept.get("of") == service:
                    out.append(kept["item"])
                elif b.get("type") == "text" and b.get("text"):
                    out.append({"role": "assistant", "content": b["text"]})
                elif b.get("type") == "tool_use":
                    out.append({"type": "function_call", "call_id": b["id"], "name": b["name"], "arguments": json.dumps(b.get("input") or {})})
        else:
            pictures = []
            for b in c:
                if b.get("type") == "tool_result":
                    inner = b.get("content") or []
                    words = text_of(inner) or "(nothing)"
                    out.append({"type": "function_call_output", "call_id": b["tool_use_id"], "output": ("Error: " + words) if b.get("is_error") else words})  # not text
                    pictures += [x for x in inner if x.get("type") == "image"]
                elif b.get("type") == "text":
                    out.append({"role": "user", "content": b["text"]})
                elif b.get("type") == "image":
                    pictures.append(b)
            if pictures:
                out.append({"role": "user", "content": [{"type": "input_text", "text": "The picture the tool gave:" if len(pictures) == 1 else "The pictures the tools gave:"}]  # not text
                            + [{"type": "input_image", "image_url": image_url(p)} for p in pictures]})
    return out


def responses_tools(tools, service):
    # OpenAI makes a tool's schema strict unless told not to; the connector's are not
    # written for that (every property required). xAI documents no such field.
    strict = {"strict": False} if service == "openai" else {}
    return [{"type": "function", "name": t["name"], "description": t["description"], "parameters": t["input_schema"], **strict} for t in tools]


def responses(base, key, model, system, tools, messages, on_text, stopping, service=""):
    """One call of the Responses API, streamed: the reply's text told as it comes."""
    body = {"model": model, "instructions": system, "input": responses_input(messages, service), "tools": responses_tools(tools, service),
            "store": False, "stream": True, "include": ["reasoning.encrypted_content"]}
    done, final, told, reason = {}, None, False, None
    for name, ev in events(post(base.rstrip("/") + "/responses", key, body)):
        if stopping():
            break
        if not isinstance(ev, dict):
            continue
        kind = ev.get("type") or name
        if kind == "response.output_text.delta" and ev.get("delta"):
            told = True
            on_text(ev["delta"])
        elif kind == "response.output_item.done" and isinstance(ev.get("item"), dict):
            done[ev.get("output_index", len(done))] = ev["item"]
        elif kind in ("response.completed", "response.incomplete"):
            r = ev.get("response") or {}
            final = r.get("output") or None
            if kind == "response.incomplete" or r.get("status") == "incomplete":
                reason = (r.get("incomplete_details") or {}).get("reason") or "incomplete"
        elif kind == "response.failed":
            err = (ev.get("response") or {}).get("error") or {}
            raise WireError("error", str(err.get("message") or TX.tr("the response failed"))[:400])
        elif kind == "error":
            err = ev.get("error") if isinstance(ev.get("error"), dict) else ev
            code = str(err.get("code") or "")
            raise WireError("busy" if "rate_limit" in code or code == "slow_down" else "error", str(err.get("message") or code or "error")[:400])
    items = final if final is not None else [done[k] for k in sorted(done)]
    content, refused, calls = [], None, 0
    for item in items:
        keep = {"item": item, "of": service}
        if item.get("type") == "function_call":
            calls += 1
            try:
                args = json.loads(item["arguments"]) if (item.get("arguments") or "").strip() else {}
            except ValueError as e:
                raise ValueError(TX.tr("{name}'s input was not JSON: {problem}", name=item.get('name'), problem=e)) from None
            content.append(Block(type="tool_use", id=item.get("call_id") or item.get("id") or f"call_{len(messages)}_{calls}", name=item.get("name", ""), input=args, extra=keep))
        elif item.get("type") == "message":
            parts = item.get("content") or []
            text = "".join(p.get("text", "") for p in parts if p.get("type") == "output_text")
            refused = next((p.get("refusal") or "" for p in parts if p.get("type") == "refusal"), refused)
            content.append(Block(type="text", text=text, extra=keep))
            if text and not told:  # a service that sent the words whole, with no pieces
                on_text(text)
        else:  # its reasoning, and any kind of item to come: kept to give back, shown to no one
            content.append(Block(type="kept", extra=keep))
    if refused is not None:
        return Message(content, "refusal", refused or None)
    if reason == "content_filter":
        return Message(content, "refusal")
    if reason == "max_output_tokens":
        return Message(content, "max_tokens")
    if reason:
        raise WireError("error", TX.tr("the answer was left unfinished ({reason})", reason=reason))
    return Message(content, "tool_use" if calls else "end_turn")
