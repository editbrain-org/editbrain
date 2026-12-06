"""Stand-ins the checks answer with, where the engine's generation worker
(python/gen_worker.py) would ask a service or ComfyUI: no key, no spending, no card.

The suite tells the engine where they listen (scripts/all_checks.sh):
$EDITBRAIN_GEN_SERVICES_AT for the services (Higgsfield under /hf, fal.ai under /fal,
/fal-price and /fal-rest, as their own documents describe them) and
$EDITBRAIN_GEN_COMFY_AT for ComfyUI (/system_stats, /prompt, /queue, /history, /view,
/upload/image, "making" a clip given to it). A check starts the one it needs with
services(clip) or comfy(clip) and steers it through what they return.
"""

import http.server
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

KEY = "check-key:0123456789abcdef"


def port_of(name):
    """The port the suite's engine was told a stand-in listens on, or 0 (any) when run
    without the suite's environment."""
    at = os.environ.get(name, "")
    return int(at.rsplit(":", 1)[1]) if at.startswith("http://127.0.0.1:") else 0


class Vendors:
    """The stand-in's state: requests made, how each goes, the price."""

    def __init__(self, clip):
        self.clip = clip
        self.reset()

    def reset(self):
        self.jobs, self.submitted, self.cancelled = {}, [], []
        self.ending = "completed"  # or "nsfw", "failed"
        self.steps = 2  # state asks before it ends
        self.price_usd = 0.5
        self.fal_unit = 0.1
        self.bad_key = False
        self.cancel_until = 1  # a request can be canceled until its state has been asked this often (then it "has started")
        self.uploads = {}  # name -> (bytes, content type, tagging header)


def handler(v):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def base(self):
            return f"http://127.0.0.1:{self.server.server_address[1]}"

        def authed(self):
            if v.bad_key or not self.headers.get("Authorization", "").startswith("Key "):
                # The request read first, as a service reads it: closed with it unread,
                # Windows resets the connection and the client never sees the 401.
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.send(401, {"detail": "Invalid credentials"})
                return False
            return True

        def body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def do_GET(self):
            p = self.path
            if p == "/file.mp4":
                data = open(v.clip, "rb").read()
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if not self.authed():
                return
            if p.startswith("/fal-price/v1/models/pricing"):
                return self.send(200, {"prices": [{"endpoint_id": p.split("=")[-1], "unit_price": v.fal_unit, "unit": "second", "currency": "USD"}], "has_more": False})
            vendor, _, rid, what = (p.strip("/").split("/") + ["", "", "", ""])[:4]
            j = v.jobs.get(rid)
            if j is None:
                return self.send(404, {"detail": "not found"})
            if what == "status":
                j["asks"] += 1
                done = j["asks"] > v.steps and not j["cancelled"]
                if vendor == "hf":
                    st = "canceled" if j["cancelled"] else (v.ending if done else ("queued" if j["asks"] == 1 else "in_progress"))
                    out = {"status": st, "request_id": rid}
                    if st == "completed":
                        out["video"] = {"url": f"{self.base()}/file.mp4"}
                    if st == "failed":
                        out["error"] = "Generation failed"
                    return self.send(200, out)
                st = "COMPLETED" if done or j["cancelled"] else ("IN_QUEUE" if j["asks"] == 1 else "IN_PROGRESS")
                return self.send(200 if st == "COMPLETED" else 202, {"status": st, "request_id": rid, "response_url": j["response_url"]})
            if vendor == "fal" and what == "result":
                if j["cancelled"]:
                    return self.send(400, {"detail": "Request was cancelled"})
                if v.ending != "completed":
                    return self.send(422, {"detail": [{"loc": ["body", "prompt"], "msg": "content flagged"}]})
                return self.send(200, {"video": {"url": f"{self.base()}/file.mp4", "content_type": "video/mp4"}})
            self.send(404, {"detail": "no such"})

        def submit(self, vendor, endpoint):
            body = self.body()
            rid = f"r{len(v.jobs) + 1}"
            v.jobs[rid] = j = {"vendor": vendor, "endpoint": endpoint, "body": body, "asks": 0, "cancelled": False,
                               "response_url": f"{self.base()}/fal/requests/{rid}/result"}
            v.submitted.append(j)
            out = {"request_id": rid, "status_url": f"{self.base()}/{vendor}/requests/{rid}/status", "cancel_url": f"{self.base()}/{vendor}/requests/{rid}/cancel"}
            if vendor == "hf":
                out.update(status="queued", expires_after=604800)
            else:
                out.update(status="IN_QUEUE", response_url=j["response_url"], queue_position=0)
            self.send(200, out)

        def cancel(self, rid):
            j = v.jobs.get(rid)
            if j is None or j["asks"] > v.cancel_until:
                return self.send(400, {"detail": "already processing"})
            j["cancelled"] = True
            v.cancelled.append(rid)
            self.send(202 if j["vendor"] == "hf" else 200, {"status": "OK"} if j["vendor"] == "fal" else {})

        def do_POST(self):
            if not self.authed():
                return
            p = self.path.strip("/")
            if p.startswith("fal-rest/storage/upload/initiate"):
                name = self.body().get("file_name") or f"f{len(v.uploads) + 1}"  # fal's storage keeps the file's own name
                return self.send(200, {"upload_url": f"{self.base()}/upload/{name}", "file_url": f"{self.base()}/public/{name}"})
            if p == "hf/files/generate-upload-url":
                ctype = self.body().get("content_type")
                name = f"f{len(v.uploads) + 1}"
                return self.send(200, {"upload_url": f"{self.base()}/upload/{name}", "public_url": f"{self.base()}/public/{name}", "content_type": ctype,
                                       "upload_headers": {"Content-Type": ctype, "x-amz-tagging": "retention=temporary"}})
            if p.startswith("hf/estimate/"):
                self.body()
                return self.send(200, {"usd": v.price_usd})
            if p.startswith("hf/requests/") and p.endswith("/cancel"):
                return self.cancel(p.split("/")[2])
            if p.startswith("hf/"):
                return self.submit("hf", p[3:])
            if p.startswith("fal/"):
                return self.submit("fal", p[4:])
            self.send(404, {"detail": "no such"})

        def do_PUT(self):
            p = self.path.strip("/")
            if p.startswith("upload/"):  # the presigned URL: no Higgsfield key sent there
                n = int(self.headers.get("Content-Length") or 0)
                v.uploads[p.split("/", 1)[1]] = (self.rfile.read(n), self.headers.get("Content-Type"), self.headers.get("x-amz-tagging"),
                                                 self.headers.get("Authorization"))
                return self.send(200, {})
            if not self.authed():
                return
            if p.startswith("fal/requests/") and p.endswith("/cancel"):
                return self.cancel(p.split("/")[2])
            self.send(404, {"detail": "no such"})

    return H


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class Fake:
    """What the stand-in was sent, and how it should answer."""
    def __init__(self, clip):
        self.clip = clip
        self.prompts, self.uploads = {}, []
        self.polls = {}
        self.refuse = None  # an /prompt answer of 400 with these node errors
        self.fail = None  # a run that fails with this message
        self.hold = False  # runs stay running (for a Stop that must come first)
        self.stopped = []  # what on_stopped gave each time the worker said ComfyUI would have been stopped
        self.on_stopped = lambda: True


def server(fake, port=0):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, kind="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            u = urlparse(self.path)
            if u.path == "/system_stats":
                return self.send(200, {"system": {"comfyui_version": "stand-in"}, "devices": []})
            if u.path == "/queue":
                running = [[0, pid] for pid, n in fake.polls.items() if n < 2 or fake.hold]
                return self.send(200, {"queue_running": running, "queue_pending": []})
            if u.path.startswith("/history/"):
                pid = u.path.rsplit("/", 1)[1]
                fake.polls[pid] = fake.polls.get(pid, 0) + 1
                if fake.polls[pid] < 3 or fake.hold:
                    return self.send(200, {})
                if fake.fail:
                    return self.send(200, {pid: {"status": {"status_str": "error", "completed": False, "messages": [
                        ["execution_error", {"node_type": "KSampler", "exception_message": fake.fail}]]}, "outputs": {}}})
                out = next(k for k, v in fake.prompts[pid].items() if v["class_type"] == "SaveVideo")
                return self.send(200, {pid: {"status": {"status_str": "success", "completed": True, "messages": []},
                                             "outputs": {out: {"images": [{"filename": "editbrain_00001_.mp4", "subfolder": "editbrain", "type": "output"}], "animated": [True]}}}})
            if u.path == "/view":
                q = parse_qs(u.query)
                ok = q.get("filename") == ["editbrain_00001_.mp4"] and q.get("subfolder") == ["editbrain"]
                return self.send(200 if ok else 404, open(fake.clip, "rb").read() if ok else {"error": "no such file"}, "video/mp4")
            self.send(404, {"error": "not here"})

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(n)
            if self.path == "/prompt":
                if fake.refuse:
                    return self.send(400, {"error": {"message": "Prompt outputs failed validation"}, "node_errors": fake.refuse})
                j = json.loads(body)
                pid = f"p{len(fake.prompts) + 1}"
                fake.prompts[pid] = j["prompt"]
                return self.send(200, {"prompt_id": pid, "number": len(fake.prompts)})
            if self.path == "/upload/image":
                fake.uploads.append(body)
                return self.send(200, {"name": "frame.png", "subfolder": "", "type": "input"})
            if self.path == "/stopped":
                fake.stopped.append(fake.on_stopped())
                return self.send(200, {})
            if self.path in ("/queue", "/interrupt", "/free"):
                return self.send(200, {})
            self.send(404, {"error": "not here"})

    ThreadingHTTPServer.allow_reuse_address = True
    s = ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


def services(clip):
    """The services' stand-in, started where the engine was told it is: (its state, the
    server). `clip`: the file every request "makes"."""
    v = Vendors(clip)
    srv = Server(("127.0.0.1", port_of("EDITBRAIN_GEN_SERVICES_AT")), handler(v))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return v, srv


def comfy(clip):
    """ComfyUI's stand-in, started where the engine was told it is: (its state, the
    server)."""
    fake = Fake(clip)
    return fake, server(fake, port_of("EDITBRAIN_GEN_COMFY_AT"))
