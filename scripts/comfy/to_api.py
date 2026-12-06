"""ComfyUI workflows in the editor's format, converted to the API format by ComfyUI's own
front end (app.graphToPrompt), in a headless browser: what editbrain's shipped workflows
are made with. A developer's tool, run with ComfyUI's Python (it has aiohttp):

    ~/ComfyUI/venv/bin/python scripts/comfy/to_api.py --comfy http://127.0.0.1:8188 \\
        --browser <chrome-headless-shell> in.json out.json [in2.json out2.json ...]

ComfyUI must be running at --comfy. Each pair: an editor-format workflow in, its API
format (the "prompt" a POST /prompt takes) out."""

import argparse
import asyncio
import json
import subprocess
import tempfile

import aiohttp

PORT = 9333


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--comfy", default="http://127.0.0.1:8188")
    ap.add_argument("--browser", required=True)
    ap.add_argument("files", nargs="+")
    a = ap.parse_args()
    assert len(a.files) % 2 == 0, "files come in pairs: in out"
    profile = tempfile.mkdtemp()
    chrome = subprocess.Popen([a.browser, f"--remote-debugging-port={PORT}", f"--user-data-dir={profile}", "--no-sandbox", "about:blank"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        async with aiohttp.ClientSession() as http:
            for _ in range(100):
                try:
                    async with http.put(f"http://127.0.0.1:{PORT}/json/new?{a.comfy}") as r:
                        tab = await r.json()
                    break
                except aiohttp.ClientError:
                    await asyncio.sleep(0.1)
            async with http.ws_connect(tab["webSocketDebuggerUrl"], max_msg_size=0) as ws:
                n = 0

                async def call(method, **params):
                    nonlocal n
                    n += 1
                    await ws.send_json({"id": n, "method": method, "params": params})
                    while True:
                        m = await ws.receive_json()
                        if m.get("id") == n:
                            if "error" in m:
                                raise RuntimeError(m["error"])
                            return m["result"]

                async def js(expr):
                    r = await call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
                    if "exceptionDetails" in r:
                        raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description") or r["exceptionDetails"])
                    return r["result"].get("value")

                for _ in range(300):  # the front end loading
                    if await js("!!(window.app && window.app.graph && window.app.graphToPrompt)"):
                        break
                    await asyncio.sleep(0.1)
                else:
                    raise RuntimeError("ComfyUI's page never had app.graphToPrompt")
                for src, dst in zip(a.files[::2], a.files[1::2]):
                    graph = json.load(open(src))
                    out = await js(f"(async () => {{ await app.loadGraphData({json.dumps(graph)}, true, false); const p = await app.graphToPrompt(); return JSON.stringify(p.output); }})()")
                    prompt = json.loads(out)
                    with open(dst, "w") as f:
                        json.dump(prompt, f, indent=1)
                    print(f"{src} -> {dst}: {len(prompt)} nodes")
    finally:
        chrome.terminate()


asyncio.run(main())
