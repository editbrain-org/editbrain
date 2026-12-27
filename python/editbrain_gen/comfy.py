"""A ComfyUI server, over its HTTP API: one on this machine, another on the network, a
rented GPU's (RunPod), or Comfy Cloud (with its key). Plain urllib, no other packages.

    c = Comfy("http://127.0.0.1:8188")
    pid = c.queue(prompt)              # an API-format workflow
    done = c.wait(pid, on_progress)    # its history entry, once it has run
    for out in c.outputs(done): c.fetch(out, folder)
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from editbrain import text as TX

CLOUD = "https://cloud.comfy.org"


class ComfyError(RuntimeError):
    pass


class Comfy:
    def __init__(self, url, key=""):
        self.url = url.rstrip("/")
        self.key = key  # Comfy Cloud's, sent as X-API-Key
        self.cloud = self.url == CLOUD
        self.client = uuid.uuid4().hex

    def _path(self, p):
        return ("/api" + p) if self.cloud else p

    def _req(self, method, p, body=None, timeout=30, raw=False, headers=None):
        h = dict(headers or {})
        if self.key:
            h["X-API-Key"] = self.key
        data = None
        if body is not None and not isinstance(body, bytes):
            data, h["Content-Type"] = json.dumps(body).encode(), "application/json"
        elif body is not None:
            data = body
        r = urllib.request.Request(self.url + self._path(p), data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=timeout) as f:
                got = f.read()
        except urllib.error.HTTPError as e:
            text = e.read().decode(errors="replace")
            try:
                j = json.loads(text)
                why = (j.get("error") or {}).get("message") if isinstance(j.get("error"), dict) else j.get("error")
                bad = j.get("node_errors") or {}
                if bad:
                    why = f"{why}: " + "; ".join(f"node {n} ({v.get('class_type')}): " + ", ".join(x.get("details") or x.get("message", "") for x in v.get("errors", []))
                                                  for n, v in bad.items())
            except ValueError:
                why = text[:300]
            raise ComfyError(TX.tr("ComfyUI said {code}: {why}", code=e.code, why=why)) from None
        except (urllib.error.URLError, OSError) as e:
            raise ComfyError(TX.tr("no ComfyUI at {url} ({problem})", url=self.url, problem=getattr(e, 'reason', e))) from None
        return got if raw else json.loads(got or b"null")

    # What it is.

    def alive(self, timeout=2):
        """Its system stats, or None if it isn't answering."""
        try:
            return self._req("GET", "/system_stats", timeout=timeout)
        except ComfyError:
            return None

    def object_info(self):
        return self._req("GET", "/object_info", timeout=60)

    def models(self, folder):
        """The model files it has in one of its folders ("checkpoints", "loras")."""
        return self._req("GET", f"/models/{folder}")

    # Running a workflow.

    def queue(self, prompt):
        """Send an API-format workflow; its prompt id. A workflow it can't run (a model
        missing, a node unknown) is refused here, saying which."""
        r = self._req("POST", "/prompt", {"prompt": prompt, "client_id": self.client})
        return r["prompt_id"]

    def status(self, pid):
        """("queued" | "running" | "done" | "failed", the history entry or None, how far)."""
        h = self._req("GET", f"/history/{pid}").get(pid)
        if h:
            st = h.get("status") or {}
            if st.get("status_str") == "error" or (st.get("completed") is False and st.get("status_str")):
                return "failed", h, 1.0
            return "done", h, 1.0
        q = self._req("GET", "/queue")
        if any(item[1] == pid for item in q.get("queue_running", [])):
            return "running", None, 0.0
        if any(item[1] == pid for item in q.get("queue_pending", [])):
            return "queued", None, 0.0
        return "queued", None, 0.0  # just sent: not listed yet

    def wait(self, pid, on_progress=None, timeout=3600, every=0.5, stop=None):
        """Wait for it to run; its history entry. on_progress(state, seconds) as it goes;
        stop() true cancels it."""
        t0 = time.monotonic()
        while True:
            state, h, _ = self.status(pid)
            if on_progress:
                on_progress(state, time.monotonic() - t0)
            if state == "done":
                return h
            if state == "failed":
                msgs = [m for m in (h.get("status") or {}).get("messages", []) if m[0] == "execution_error"]
                why = msgs[0][1].get("exception_message", "").strip() if msgs else TX.tr("it failed")
                node = msgs[0][1].get("node_type", "") if msgs else ""
                raise ComfyError(TX.tr("ComfyUI couldn't make it ({node}): {why}", node=node, why=why) if node else TX.tr("ComfyUI couldn't make it: {why}", why=why))
            if stop and stop():
                self.cancel(pid)
                raise ComfyError("canceled")
            if time.monotonic() - t0 > timeout:
                self.cancel(pid)
                raise ComfyError(TX.tr("not made in {seconds} s: canceled", seconds=timeout))
            time.sleep(every)

    def cancel(self, pid):
        try:
            self._req("POST", "/queue", {"delete": [pid]})
            self._req("POST", "/interrupt", {"prompt_id": pid})
        except ComfyError:
            pass

    def free(self):
        """Unload its models, giving the card's memory back (editbrain playing needs it)."""
        try:
            self._req("POST", "/free", {"unload_models": True, "free_memory": True})
        except ComfyError:
            pass

    # Files.

    def outputs(self, history):
        """The files a run saved: [{"filename", "subfolder", "type", "node"}], videos and
        audio first, then images."""
        found = []
        for node, out in (history.get("outputs") or {}).items():
            for kind in ("videos", "gifs", "audio", "images"):
                for f in out.get(kind) or []:
                    if f.get("type", "output") == "output":
                        found.append({**f, "node": node, "kind": kind})
        order = {"videos": 0, "gifs": 0, "audio": 1, "images": 2}
        return sorted(found, key=lambda f: order[f["kind"]])

    def fetch(self, out, folder, name=None):
        """Download one output into folder (as `name`, else its own); its path."""
        q = urllib.parse.urlencode({"filename": out["filename"], "subfolder": out.get("subfolder", ""), "type": out.get("type", "output")})
        data = self._req("GET", f"/view?{q}", raw=True, timeout=600)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name or out["filename"])
        with open(path + ".part", "wb") as f:
            f.write(data)
        os.replace(path + ".part", path)
        return path

    def upload_image(self, path):
        """Send a picture (a frame to start a shot from); the name a LoadImage node takes."""
        boundary = uuid.uuid4().hex
        name = os.path.basename(path)
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{name}\"\r\nContent-Type: application/octet-stream\r\n\r\n").encode()
        body += open(path, "rb").read() + f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n--{boundary}--\r\n".encode()
        r = self._req("POST", "/upload/image", body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})  # not text
        return r["name"] if not r.get("subfolder") else f"{r['subfolder']}/{r['name']}"
