// The relay's logic against a stand-in for GitHub: node test.mjs
// (docs/bug-notes.md). Nothing leaves the machine.
import { readFileSync, writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { webcrypto } from "node:crypto";

globalThis.crypto ??= webcrypto; // a Worker has it; an older Node does not

const dir = mkdtempSync(join(tmpdir(), "bug-relay-"));
writeFileSync(join(dir, "worker.mjs"), readFileSync(new URL("./worker.js", import.meta.url)));
const worker = (await import(join(dir, "worker.mjs"))).default;

const issues = []; // {number, title, body, labels, comments: []}
const files = [];
const calls = [];
globalThis.fetch = async (url, init) => {
  const path = new URL(url).pathname.replace("/repos/editbrain-org/bug-notes", "");
  const q = new URL(url).searchParams;
  const body = init.body ? JSON.parse(init.body) : undefined;
  calls.push([init.method, path, init.headers.authorization]);
  const ok = (v, status = 200) => new Response(JSON.stringify(v), { status });
  if (init.method === "GET" && path === "/issues") {
    const label = q.get("labels");
    return ok(issues.filter((i) => i.labels.includes(label)).slice(0, 1).map((i) => ({ number: i.number, comments: i.comments.length })));
  }
  if (init.method === "POST" && path === "/issues") {
    issues.push({ number: issues.length + 1, ...body, comments: [] });
    return ok({ number: issues.length }, 201);
  }
  const m = path.match(/^\/issues\/(\d+)\/comments$/);
  if (init.method === "POST" && m) {
    issues[Number(m[1]) - 1].comments.push(body.body);
    return ok({}, 201);
  }
  if (init.method === "PUT" && path.startsWith("/contents/")) {
    files.push(path);
    return ok({ content: { html_url: "https://github.example/" + path } }, 201);
  }
  return ok({}, 404);
};

const kv = new Map();
const env = { REPO: "editbrain-org/bug-notes", GITHUB_TOKEN: "t0ken", LIMITS: { get: async (k) => kv.get(k), put: async (k, v) => kv.set(k, v) } };
const post = (note, ip = "10.0.0.1") =>
  worker.fetch(new Request("https://editbrain.org/bug-notes", { method: "POST", headers: { "content-type": "application/json", "cf-connecting-ip": ip }, body: JSON.stringify(note) }), env);
const ask = (fp) => worker.fetch(new Request("https://editbrain.org/bug-notes?fingerprint=" + fp), env);

let failed = 0;
const expect = (ok, what) => {
  console.log(`  ${ok ? "ok" : "FAIL"}: ${what}`);
  if (!ok) failed++;
};

let r = await (await post({ version: "0.1.0", title: "the bin went blank", text: "# Bug note: the bin went blank\n\nwords", fingerprint: "", email: "" })).json();
expect(r.ok && r.known === 1 && issues.length === 1 && issues[0].title === "the bin went blank" && issues[0].labels.join() === "bug note" && issues[0].body.includes("No email given."),
  "a typed note becomes an issue, labeled a bug note");
expect(calls.every((c) => c[2] === "Bearer t0ken"), "every call to GitHub carries the token, which the answer never does");

const fp = "0123456789ab";
r = await (await post({ version: "0.1.0", title: "an error", text: "error ValueError: x", fingerprint: fp, email: "editor@example.com" })).json();
expect(r.ok && r.known === 1 && issues.length === 2 && issues[1].labels.includes("fp-" + fp) && issues[1].body.includes("From: editor@example.com"), "a caught error becomes an issue with its fingerprint's label, the email in it");
expect((await (await ask(fp)).json()).known === 1 && (await (await ask("ffffffffffff")).json()).known === 0, "asked about: one has it, none has another");
r = await (await post({ version: "0.1.0", title: "the same error", text: "error ValueError: y", fingerprint: fp }, "10.0.0.2")).json();
expect(r.ok && r.known === 2 && issues.length === 2 && issues[1].comments.length === 1 && issues[1].comments[0].includes("the same error"), "the same error again is added to its issue, not filed anew");
expect((await (await ask(fp)).json()).known === 2, "and is counted");

r = await (await post({ title: "with a picture", text: "words", picture: "aGVsbG8=" }, "10.0.0.3")).json();
expect(r.ok && files.length === 1 && files[0].startsWith("/contents/pictures/") && issues[2].body.includes("Picture: https://github.example/"), "a picture is kept in the repository and linked from the issue");

let res = await post({ title: "empty", text: "   " }, "10.0.0.4");
expect(res.status === 400 && !(await res.json()).ok, "an empty note is refused");
res = await post({ title: "long", text: "x".repeat(200_001) }, "10.0.0.4");
expect(res.status === 413, "one too long is refused");
res = await post({ title: "bad", text: "words", picture: "<script>" }, "10.0.0.4");
expect(res.status === 400, "a picture that is not one is refused");
const before = issues.length;
let last;
for (let k = 0; k < 13; k++) last = await post({ title: "flood " + k, text: "words" }, "10.9.9.9");
expect(last.status === 429 && issues.length === before + 12 && (await last.json()).said.includes("too many"), "the thirteenth in an hour from one address is refused, and said why");
res = await worker.fetch(new Request("https://editbrain.org/elsewhere"), env);
expect(res.status === 404, "nothing else is answered");
globalThis.fetch = async () => new Response("no", { status: 500 });
res = await post({ title: "GitHub down", text: "words" }, "10.0.0.5");
r = await res.json();
expect(res.status === 502 && !r.ok && !JSON.stringify(r).includes("t0ken") && !JSON.stringify(r).includes("GitHub answered"), "GitHub failing is said plainly, with nothing of the relay's own shown");

console.log(failed ? `bug relay: FAIL (${failed})` : "bug relay: PASS");
process.exit(failed ? 1 : 0);
