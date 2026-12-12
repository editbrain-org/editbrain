"""The Assistant with a service other than Claude (editbrain_ai/services.py, wires.py).

    .venv/bin/python python/assistant_services_check.py

No window, and no service: a stand-in server on this machine answers as each wire's
service does, and keeps what it was sent.
- The models: every service's are listed, each of its service; one not listed is named
  with its service before it; one no service has is refused.
- Chat Completions (Gemini): the conversation goes as the service takes it; a reply's
  words are told as they come; a tool call sent in pieces is joined, one sent whole with
  no index is taken too, and what the service kept with it (a thought signature) goes
  back with it, unchanged; a tool's picture follows its answer in a message of the
  user's; the tool runs and the loop goes on to the answer.
- The Responses API (OpenAI, Grok): nothing kept by the service; a reply's items go back
  whole, in order, its reasoning with them, to the service that gave them and no other;
  OpenAI's tools say they are not strict and xAI's say nothing; an answer cut short and a
  refusal are said as such.
- A key not accepted, a rate limit and a service not reached are each said plainly, the
  first asking for the key again; with no key kept, nothing is sent.
- The model chosen by the machine's preference is the one a conversation starts with.
- A service's models are its own list, asked with the key: what the Assistant can't talk
  to left out, those listed here first, kept for when the service can't be asked, and a
  model only the service lists named with its service before it.
- A model on this machine: the Local model service needs no key, takes its address from
  the machine's preference, lists what the server has, and is "local" to the AI policy.
- The user's own file adds a service and names models, with no build; one that can't be
  used is left out, and why is said.
"""

import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
os.environ["EDITBRAIN_CONFIG"] = tempfile.mkdtemp(prefix="assistant-services-")  # the user's file and the kept lists: none of the machine's


class Check:
    def __init__(self):
        self.failed = 0

    def expect(self, ok, what):
        print(("  ok: " if ok else "  FAIL: ") + what)
        self.failed += 0 if ok else 1


class Service:
    """The stand-in: each request takes the next reply (a status and a body, or a list of
    events sent as a stream); every request is kept."""

    def __init__(self):
        self.replies, self.requests, self.listed, self.asked = [], [], {"data": []}, []
        me = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                me.asked.append({"path": self.path, "key": self.headers.get("Authorization"), "x": self.headers.get("x-api-key")})
                raw = json.dumps(me.listed).encode()
                self.send_response(200 if me.listed is not None else 401)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                me.requests.append({"path": self.path, "key": self.headers.get("Authorization"), "body": body})
                reply = me.replies.pop(0)
                if isinstance(reply, tuple):
                    status, said = reply
                    raw = json.dumps(said).encode()
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for ev in reply:
                    if isinstance(ev, tuple):  # (event name, data), as the Responses API frames them
                        self.wfile.write(f"event: {ev[0]}\n".encode())
                        ev = ev[1]
                    self.wfile.write(b"data: " + (ev if isinstance(ev, str) else json.dumps(ev)).encode() + b"\n\n")
                    self.wfile.flush()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


class Tool:
    def __init__(self, name):
        self.name, self.description = name, f"the {name} tool"
        self.inputSchema = {"type": "object", "properties": {"what": {"type": "string"}}}


class Got:
    def __init__(self, content):
        self.content, self.isError = content, False


class Part:
    def __init__(self, **k):
        self.__dict__.update(k)


class Connector:
    """The connector's server, with two tools: `status` answers in words, `look` with a picture."""
    instructions = "You are connected to editbrain."

    def __init__(self):
        self.called = []

    async def list_tools(self):
        return [Tool("status"), Tool("look")]

    async def call_tool(self, name, args):
        self.called.append((name, args))
        if name == "look":
            return Got([Part(type="text", text="the frame"), Part(type="image", mimeType="image/png", data="QUJD")])
        return Got([Part(type="text", text="all is well")])


def chunk(**delta):
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": None}]}


def main():
    from editbrain_ai import assistant as AI
    from editbrain_ai import services as S
    c = Check()
    kept = {}
    S.api_key = lambda service="claude": kept.get(service)  # no keyring is touched
    for v in [v for d in S.SERVICES.values() for v in d["env"]]:
        os.environ.pop(v, None)
    from editbrain import ai_policy as AIP
    AIP.why_not = lambda engine, where, what="it": ""  # the policy has its own check

    print("== the models")
    listed = S.models()
    c.expect({s for _, _, s in listed} == {"claude", "openai", "gemini", "grok"} and list(S.SERVICES)[-1] == "local" and listed[0][0] == S.DEFAULT_MODEL == AI.MODELS[0][0],
             f"every service's models are listed, Claude's first ({[m for m, _, _ in listed]})")
    c.expect(all(S.service_of(m) == s for m, _, s in listed) and S.service_of("openai:new-one") == "openai" and S.model_id("openai:new-one") == "new-one"
             and S.model_id("gemini-4-carbon") == "gemini-4-carbon", "each is of its service; one not listed is named with its service before it")
    try:
        S.service_of("nobody:x")
        c.expect(False, "a model no service has is refused")
    except ValueError as e:
        c.expect("openai:model-id" in str(e), f"a model no service has is refused, saying how one is named ({str(e)[:70]}…)")
    c.expect(S.SERVICES["gemini"]["wire"] == "chat" and S.SERVICES["openai"]["wire"] == S.SERVICES["grok"]["wire"] == "responses"
             and len({d["key_name"] for d in S.SERVICES.values()}) == 5 and "xai_api_key" in S.store_command("grok"),
             "Gemini by Chat Completions, OpenAI and Grok by the Responses API, each with a key of its own in the keyring")
    c.expect("only 12 characters" in S.key_problem("x" * 12, "gemini") and not S.key_problem("AQ." + "x" * 40, "gemini") and "sk-ant-" in S.key_problem("x" * 60, "claude"),
             "a key come in short is refused; only Claude's is held to how it starts")

    sv, conn = Service(), Connector()
    steps = []

    def convo(model):
        steps.clear()
        return AI.Conversation(conn, lambda kind, **d: steps.append((kind, d)), model=model, bases={s: sv.base for s in S.SERVICES})

    def told():
        return "".join(d["text"] for k, d in steps if k == "text")

    def errors():
        return [d for k, d in steps if k == "error"]

    print("== with no key kept")
    cv = convo("gemini-4-carbon")
    cv.send("hello")
    c.expect(not sv.requests and errors() and errors()[0].get("key") and "Gemini" in errors()[0]["message"] and cv.messages == [],
             f"nothing is sent, and it asks for Gemini's key ({errors()[0]['message'] if errors() else steps})")

    print("== Chat Completions (Gemini)")
    kept["gemini"] = "gemini-key"
    sig = {"google": {"thought_signature": "SIG=="}}
    sv.replies += [
        [chunk(content="One "), chunk(content="moment."),
         chunk(tool_calls=[{"index": 0, "id": "c1", "type": "function", "function": {"name": "status", "arguments": "{\"wh"}, "extra_content": sig}]),
         chunk(tool_calls=[{"index": 0, "function": {"arguments": "at\": \"now\"}"}}]),
         chunk(tool_calls=[{"id": "c2", "type": "function", "function": {"name": "look", "arguments": "{}"}}]),  # whole, with no index
         {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}, "[DONE]"],
        [chunk(content="All is well."), {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}, "[DONE]"],
    ]
    cv = convo("gemini-4-carbon")
    cv.send("how is it?")
    first, second = (sv.requests + [None, None])[:2]
    c.expect(first is not None and first["path"] == "/v1/chat/completions" and first["key"] == "Bearer gemini-key" and first["body"]["model"] == "gemini-4-carbon"
             and first["body"]["stream"] is True and first["body"]["messages"][0]["role"] == "system" and "You are the Assistant" in first["body"]["messages"][0]["content"]
             and first["body"]["messages"][1] == {"role": "user", "content": "how is it?"},
             "asked of its chat completions address with the key, the rules as the system's words, then the person's")
    tools = first["body"]["tools"] if first else []
    c.expect([t["function"]["name"] for t in tools] == ["look", "status", "offer_choice"] and all(t["type"] == "function" and t["function"]["parameters"]["type"] == "object" for t in tools),
             f"the connector's tools as functions ({[t['function']['name'] for t in tools]})")
    c.expect(told() == "One moment.All is well." and conn.called == [("status", {"what": "now"}), ("look", {})] and steps[-1] == ("done", {"stop": "end_turn"}),
             f"its words are told as they come, both tools run (one sent in pieces, one whole), and it ends ({told()!r}, {conn.called}, {steps[-1]})")
    back = second["body"]["messages"] if second else []
    said = next((m for m in back if m["role"] == "assistant"), {})
    c.expect(said.get("content") == "One moment." and [(t["id"], t["function"]["name"], json.loads(t["function"]["arguments"])) for t in said.get("tool_calls", [])] == [("c1", "status", {"what": "now"}), ("c2", "look", {})]
             and said["tool_calls"][0].get("extra_content") == sig and "extra_content" not in said["tool_calls"][1],
             "its reply goes back with both calls, the first's thought signature unchanged")
    after = back[back.index(said) + 1:] if said in back else []
    c.expect([m["role"] for m in after] == ["tool", "tool", "user"] and after[0] == {"role": "tool", "tool_call_id": "c1", "content": "all is well"}
             and after[1]["content"] == "the frame" and after[2]["content"][1] == {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}},
             f"then each tool's answer in order, and the picture after them in a message of the user's ({[m['role'] for m in after]})")

    print("== the Responses API (OpenAI)")
    kept["openai"], kept["grok"] = "openai-key", "xai-key"
    sv.requests.clear()
    conn.called.clear()
    reasoning = {"type": "reasoning", "id": "rs_1", "encrypted_content": "ENC", "summary": []}
    call = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "look", "arguments": "{\"what\": \"frame\"}", "status": "completed"}
    words = {"type": "message", "id": "msg_1", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": "Looking.", "annotations": []}]}
    answer = {"type": "message", "id": "msg_2", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": "It is a frame.", "annotations": []}]}
    sv.replies += [
        [("response.created", {"type": "response.created"}),
         ("response.output_item.done", {"type": "response.output_item.done", "output_index": 0, "item": reasoning}),
         ("response.output_text.delta", {"type": "response.output_text.delta", "delta": "Look"}),
         ("response.output_text.delta", {"type": "response.output_text.delta", "delta": "ing."}),
         ("response.output_item.done", {"type": "response.output_item.done", "output_index": 1, "item": words}),
         ("response.output_item.done", {"type": "response.output_item.done", "output_index": 2, "item": call}),
         ("response.completed", {"type": "response.completed", "response": {"status": "completed", "output": [reasoning, words, call]}})],
        # The second reply as a service sends it with no item events and no pieces: whole, at the end.
        [{"type": "response.completed", "response": {"status": "completed", "output": [answer]}}, "[DONE]"],
    ]
    cv = convo("gpt-6.3-astra")
    cv.send("what is on screen?")
    first, second = (sv.requests + [None, None])[:2]
    b = first["body"] if first else {}
    c.expect(first is not None and first["path"] == "/v1/responses" and first["key"] == "Bearer openai-key" and b["model"] == "gpt-6.3-astra" and b["store"] is False and b["stream"] is True
             and "You are the Assistant" in b["instructions"] and b["input"] == [{"role": "user", "content": "what is on screen?"}] and "reasoning.encrypted_content" in b["include"],
             "asked of its responses address: nothing kept by the service, the rules as its instructions, its reasoning asked back")
    c.expect([t["name"] for t in b.get("tools", [])] == ["look", "status", "offer_choice"] and all(t["type"] == "function" and t["strict"] is False and "function" not in t for t in b.get("tools", [])),
             "the tools flat, each saying it is not strict")
    c.expect(told() == "Looking.It is a frame." and conn.called == [("look", {"what": "frame"})] and steps[-1] == ("done", {"stop": "end_turn"}),
             f"its words are told (in pieces, and whole when it sends none), the tool runs, and it ends ({told()!r}, {conn.called})")
    back = second["body"]["input"] if second else []
    c.expect(back[1:4] == [reasoning, words, call] and back[4] == {"type": "function_call_output", "call_id": "call_1", "output": "the frame"}
             and back[5]["role"] == "user" and back[5]["content"][1] == {"type": "input_image", "image_url": "data:image/png;base64,QUJD"},
             "its reply's items go back whole and in order, the reasoning first, then the tool's answer, then its picture in a message of the user's")

    print("== on to another service, the same conversation")
    sv.requests.clear()
    sv.replies.append([{"type": "response.completed", "response": {"status": "completed", "output": [dict(answer, id="msg_3")]}}])
    cv.model = "grok-4.7"
    cv.send("and now?")
    b = sv.requests[0]["body"] if sv.requests else {}
    kinds = [i.get("type") or i.get("role") for i in b.get("input", [])]
    c.expect(sv.requests and sv.requests[0]["key"] == "Bearer xai-key" and b["model"] == "grok-4.7" and reasoning not in b["input"] and "reasoning" not in kinds
             and {"role": "assistant", "content": "Looking."} in b["input"] and {"type": "function_call", "call_id": "call_1", "name": "look", "arguments": "{\"what\": \"frame\"}"} in b["input"],
             f"Grok is given the words and the calls, never OpenAI's own items or its reasoning ({kinds})")
    c.expect(all("strict" not in t for t in b.get("tools", [])), "and its tools say nothing of strict")
    sv.requests.clear()
    sv.replies.append([chunk(content="Fine."), "[DONE]"])
    cv.model = "gemini-4-hydrogen"
    cv.send("and you?")
    msgs = sv.requests[0]["body"]["messages"] if sv.requests else []
    calls = [t for m in msgs if m["role"] == "assistant" for t in m.get("tool_calls", [])]
    c.expect(calls and all(set(t) == {"id", "type", "function"} for t in calls) and [m["role"] for m in msgs].count("tool") == 1,
             "Gemini is given the same conversation in its own shapes, nothing of another service's kept in it")
    claude = AI.for_claude(cv.messages)
    blocks = [x for m in claude if not isinstance(m["content"], str) for x in m["content"]]
    c.expect(all("extra" not in x and x["type"] in ("text", "tool_use", "tool_result") for x in blocks) and any(x["type"] == "tool_use" for x in blocks),
             "and Claude would be given it with nothing but its own kinds of block")

    print("== an answer cut short, and a refusal")
    sv.replies.append([{"type": "response.incomplete", "response": {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}, "output": [words]}}])
    cv = convo("gpt-6-luna")
    cv.send("go on")
    c.expect(errors() and "ran past its length" in errors()[0]["message"], f"cut short by its length, it says so ({errors()[0]['message'] if errors() else steps})")
    sv.replies.append([{"type": "response.completed", "response": {"status": "completed", "output": [
        {"type": "message", "role": "assistant", "content": [{"type": "refusal", "refusal": "I can't help with that."}]}]}}])
    cv = convo("gpt-6-luna")
    cv.send("do the thing")
    c.expect(errors() and errors()[0]["message"] == "OpenAI declined that: I can't help with that.", f"a refusal is said, with its reason ({errors()[0]['message'] if errors() else steps})")

    print("== what a service refuses")
    for status, body, model, want, key in (
            (401, {"error": {"message": "Incorrect API key provided", "type": "invalid_request_error"}}, "gpt-6-luna", "OpenAI didn't accept the API key", True),
            (400, [{"error": {"code": 400, "message": "API key not valid. Please pass a valid API key."}}], "gemini-4-carbon", "Gemini didn't accept the API key", True),
            (429, {"error": {"message": "Rate limit reached"}}, "grok-4.3", "Grok is busy", False),
            (402, {"error": {"message": "credit depleted"}}, "gemini-4-carbon", "no credit left", False),
            (500, {"error": {"message": "server trouble"}}, "grok-4.7", "Grok answered with an error (500): server trouble", False)):
        sv.replies.append((status, body))
        cv = convo(model)
        cv.send("hello")
        got = errors()[0] if errors() else {}
        c.expect(want in got.get("message", "") and bool(got.get("key")) == key and (cv.messages == [] if key else True),
                 f"{status} from {S.SERVICES[S.service_of(model)]['name']}: {got.get('message', steps)!r}" + (", the words taken back to say again" if key else ""))
    print("== a service's own list of models")
    sv.listed = {"data": [{"id": "gpt-7-new"}, {"id": "gpt-6.3-astra"}, {"id": "gpt-image-2"}, {"id": "text-embedding-4"}, {"id": "gpt-6-luna"}, {"id": "whisper-2"}]}
    before = S.offered("openai")
    got = S.refresh("openai", sv.base)
    c.expect([m for m, _ in before] == ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6-luna"] and sv.asked[-1] == {"path": "/v1/models", "key": "Bearer openai-key", "x": None},
             "before it is asked, the models listed here; asked at its models address with the key")
    c.expect([m for m, _ in got] == ["gpt-6.3-astra", "gpt-6-luna", "openai:gpt-7-new"] and S.offered("openai") == got and S.asked_at("openai") > 0,
             f"then its own: those listed here first, one it no longer has gone, a new one named with its service, pictures and the rest left out, and kept ({[m for m, _ in got]})")
    c.expect(S.service_of("openai:gpt-7-new") == "openai" and S.model_id("openai:gpt-7-new") == "gpt-7-new" and S.model_name("openai:gpt-7-new") == "gpt-7-new",
             "the new one can be chosen and is sent by its own id")
    sv.listed = {"data": [{"id": "claude-opus-6", "display_name": "Claude Opus 6"}, {"id": "claude-opus-5-5", "display_name": "Claude Opus 5.5"}]}
    kept["claude"] = "sk-ant-key"
    got = S.refresh("claude", sv.base)
    c.expect(got == [("claude-opus-5-5", "Claude Opus 5.5"), ("claude:claude-opus-6", "Claude Opus 6")] and sv.asked[-1]["x"] == "sk-ant-key" and sv.asked[-1]["key"] is None,
             f"Claude's by its own header, each with the name it gives ({got})")
    sv.listed = {"data": [{"id": "models/gemini-4-carbon"}, {"id": "models/gemini-5-neon"}, {"id": "models/gemini-embedding-2"}, {"id": "models/veo-4"}]}
    c.expect([m for m, _ in S.refresh("gemini", sv.base)] == ["gemini-4-carbon", "gemini:gemini-5-neon"], "Gemini's, named as it names them without what it puts before")
    sv.listed = {"data": [{"id": "grok-4.20-0309-reasoning", "created": 100}, {"id": "grok-4.3", "created": 200}, {"id": "grok-4.6", "created": 300}, {"id": "grok-4.7", "created": 400},
                          {"id": "grok-4.6-2026-05-01", "created": 350}, {"id": "grok-imagine-2", "created": 500}]}
    got = [m for m, _ in S.refresh("grok", sv.base)]
    c.expect(got == ["grok-4.7", "grok-4.3", "grok:grok-4.6", "grok:grok-4.20-0309-reasoning"],
             f"a service that dates its models: the newest first after those listed here, a dated copy of one there left out ({got})")
    sv.listed = {"data": [{"id": "models/gemini-4-carbon"}, {"id": "models/gemini-9-x"}, {"id": "models/gemini-10-x"}, {"id": "models/gemini-3.5-transcribe"}, {"id": "models/nano-banana-3"}]}
    got = [m for m, _ in S.refresh("gemini", sv.base)]
    c.expect(got == ["gemini-4-carbon", "gemini:gemini-10-x", "gemini:gemini-9-x"], f"one that doesn't: by their numbers, 10 before 9; a model for transcripts left out ({got})")
    was = S.SERVICES["gemini"]["skip"]
    S.SERVICES["gemini"]["skip"] = was + ("-9-",)
    c.expect([m for m, _ in S.offered("gemini")] == ["gemini-4-carbon", "gemini:gemini-10-x"], "a word to skip that is newer than the kept list is held to without asking again")
    S.SERVICES["gemini"]["skip"] = was
    with open(S.kept_file(), encoding="utf-8") as f:
        all_kept = json.load(f)
    all_kept.pop("grok")
    with open(S.kept_file(), "w", encoding="utf-8") as f:
        json.dump(all_kept, f)
    sv.listed = None
    try:
        S.refresh("grok", sv.base)
        c.expect(False, "refused, the list stays")
    except OSError as e:
        c.expect([m for m, _ in S.offered("grok")] == ["grok-4.7", "grok-4.3"] and "401" in str(e), f"a service that refuses leaves the list as it was, saying so ({e})")
    cv = convo("claude:claude-opus-6")
    c.expect(cv.params()["model"] == "claude-opus-6", "a model of Claude's only its list has is sent by its own id")

    print("== a model on this machine")

    class Prefs:
        def __init__(self, value):
            self.value = value

        def preferences(self, prefix):
            return {prefix: self.value} if self.value else {}
    c.expect(S.bases(Prefs("")) == {} and S.bases(Prefs("192.168.1.9:1234")) == {"local": "http://192.168.1.9:1234/v1"} and S.bases(Prefs("http://box:8000/v1/")) == {"local": "http://box:8000/v1"},
             "its address is the machine's preference, with or without http and /v1; unset, Ollama's on this machine")
    c.expect(not S.needs_key("local") and S.has_key("local") and AI.where("local:llama")[0] == "local" and AI.where("local:llama", {"local": "http://192.168.1.9:1234/v1"})[0] == "service"
             and AI.where("gpt-6-luna")[0] == "service" and AI.where("claude-opus-5-5")[0] == "service",
             "it needs no key; on this machine it is local to the AI policy, on another machine a service, as the services are")
    sv.listed = {"data": [{"id": "qwen3-coder:30b"}, {"id": "llama4:70b"}]}
    got = S.refresh("local", sv.base)
    c.expect([m for m, _ in got] == ["local:qwen3-coder:30b", "local:llama4:70b"] and sv.asked[-1]["key"] is None and S.model_id("local:qwen3-coder:30b") == "qwen3-coder:30b",
             f"its models are whatever the server lists, asked with no key ({[m for m, _ in got]})")
    sv.requests.clear()
    sv.replies.append([chunk(content="Here.")])
    cv = convo("local:qwen3-coder:30b")
    cv.send("hello")
    r = sv.requests[0] if sv.requests else {}
    c.expect(told() == "Here." and r.get("key") is None and r["body"]["model"] == "qwen3-coder:30b" and r["path"] == "/v1/chat/completions", "and it answers, asked with no key by the model's own name")

    print("== the user's own file")
    with open(S.user_file(), "w") as f:
        json.dump({"services": {"mistral": {"name": "Mistral", "wire": "chat", "base": sv.base, "env": ["MISTRAL_CHECK_KEY"], "models": ["mistral-large"]},
                                "openai": {"models": ["gpt-7-preview"], "wire": "chat"}, "broken": {"wire": "telegraph"}}}, f)
    S.load_user()
    os.environ["MISTRAL_CHECK_KEY"] = "mistral-key"
    c.expect(S.service_of("mistral-large") == "mistral" and S.SERVICES["mistral"]["key_name"] == "mistral_api_key" and S.has_key("mistral"),
             "a service it adds is one of the services, with a key of its own")
    c.expect("gpt-7-preview" in [m for m, _ in S.offered("openai")] and S.SERVICES["openai"]["wire"] == "responses" and len(S.SERVICES["openai"]["models"]) == 4,
             "a model it names for a service here is offered beside the service's own; how the service is spoken to stays")
    c.expect("broken" not in S.SERVICES and "\"broken\" needs" in S.USER_PROBLEM, f"one that can't be used is left out, and why is said ({S.USER_PROBLEM[-60:]})")
    sv.requests.clear()
    sv.replies.append([chunk(content="Bonjour.")])
    cv = convo("mistral-large")
    cv.send("hello")
    c.expect(told() == "Bonjour." and sv.requests and sv.requests[0]["key"] == "Bearer mistral-key", "and it answers, with its key")
    os.remove(S.user_file())

    sv.server.shutdown()
    sv.server.server_close()
    cv = convo("grok-4.7")
    cv.send("hello")
    c.expect(errors() and "Couldn't reach Grok" in errors()[0]["message"], f"not reached, it says so ({errors()[0]['message'] if errors() else steps})")

    print("== the model the preference names")

    class Engine:
        def __init__(self, value):
            self.value = value

        def preferences(self, prefix):
            return {S.MODEL_PREFERENCE: self.value} if self.value is not None else {}
    c.expect(AI.saved_model(Engine("grok-4.3")) == "grok-4.3" and AI.saved_model(Engine("openai:new-one")) == "openai:new-one"
             and AI.saved_model(Engine(None)) == S.DEFAULT_MODEL and AI.saved_model(Engine("nobody:x")) == S.DEFAULT_MODEL and AI.saved_model(None) == S.DEFAULT_MODEL,
             "is the one a conversation starts with; unset, or one no service has, the first of Claude's")

    print("Assistant services check: " + ("PASS" if not c.failed else f"FAIL ({c.failed})"))
    sys.exit(1 if c.failed else 0)


if __name__ == "__main__":
    main()
