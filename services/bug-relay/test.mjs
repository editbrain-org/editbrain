// The relay's logic against a stand-in for GitHub: node test.mjs
// (docs/bug-notes.md). Nothing leaves the machine.
import { readFileSync, writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { webcrypto, generateKeyPairSync, verify } from "node:crypto";

globalThis.crypto ??= webcrypto; // a Worker has it; an older Node does not

const dir = mkdtempSync(join(tmpdir(), "bug-relay-"));
writeFileSync(join(dir, "worker.mjs"), readFileSync(new URL("./worker.js", import.meta.url)));
const worker = (await import(join(dir, "worker.mjs"))).default;

const appKeys = generateKeyPairSync("rsa", { modulusLength: 2048 });
const minted = [];
const issues = []; // the notes' repository: {number, title, body, labels, comments: []}
const open_ = []; // the public one's
const files = [];
const calls = [];
const mails = [];
const jmap = { identities: [{ id: "id-1", email: "someone@example.org" }, { id: "id-2", email: "*@editbrain.example" }], made: [], sent: [] };
const PRIVATE = "/repos/editbrain-org/bug-notes";
const PUBLIC = "/repos/editbrain-org/editbrain";
globalThis.fetch = async (url, init) => {
  const at = new URL(url);
  const body = init.body ? JSON.parse(init.body) : undefined;
  const ok = (v, status = 200) => new Response(JSON.stringify(v), { status });
  if (at.host === "jmap.example") {
    // A mail host speaking JMAP: its session, then what it holds, then the sending.
    if (init.headers.authorization !== "Bearer ma1l") return ok({}, 401);
    if (at.pathname === "/session") return ok({ apiUrl: "https://jmap.example/api", primaryAccounts: { "urn:ietf:params:jmap:mail": "acc", "urn:ietf:params:jmap:submission": "acc" } });
    const answers = body.methodCalls.map(([name, args, tag]) => {
      if (name === "Mailbox/get") return [name, { list: [{ id: "mb-in", role: "inbox" }, { id: "mb-dr", role: "drafts" }, { id: "mb-se", role: "sent" }] }, tag];
      if (name === "Identity/get") return [name, { list: jmap.identities }, tag];
      if (name === "Email/set") { jmap.made.push(args.create.m); return [name, { created: { m: { id: "e1" } } }, tag]; }
      if (name === "EmailSubmission/set") { jmap.sent.push(args); return [name, { created: { s: { id: "s1" } } }, tag]; }
      return ["error", { type: "unknownMethod" }, tag];
    });
    return ok({ methodResponses: answers });
  }
  if (at.host === "mail.example") {
    mails.push({ ...body, token: init.headers.authorization });
    return ok({});
  }
  calls.push([init.method, at.pathname, init.headers.authorization]);
  if (/^\/repos\/[^/]+\/[^/]+\/installation$/.test(at.pathname) || /^\/app\/installations\/\d+\/access_tokens$/.test(at.pathname)) {
    // The app's own calls: signed by its key, for nine minutes, in its number's name.
    const [h, p, sig] = init.headers.authorization.replace("Bearer ", "").split(".");
    const claims = JSON.parse(Buffer.from(p, "base64url").toString());
    const good = verify("RSA-SHA256", Buffer.from(`${h}.${p}`), appKeys.publicKey, Buffer.from(sig, "base64url")) && claims.iss === "4242" && claims.exp - claims.iat <= 600;
    if (!good) return ok({}, 401);
    if (at.pathname.endsWith("/installation")) return ok({ id: at.pathname.includes("bug-notes") ? 7 : 8 });
    minted.push(at.pathname);
    return ok({ token: at.pathname.includes("/7/") ? "app-private" : "app-public", expires_at: new Date(Date.now() + 3_600_000).toISOString() }, 201);
  }
  if (at.pathname.startsWith(PUBLIC + "/")) {
    const path = at.pathname.slice(PUBLIC.length);
    if (init.method === "POST" && path === "/issues") {
      open_.push({ number: open_.length + 1, ...body, comments: [] });
      return ok({ number: open_.length, html_url: `https://github.example/editbrain/issues/${open_.length}` }, 201);
    }
    const m = path.match(/^\/issues\/(\d+)\/comments$/);
    if (init.method === "POST" && m) {
      open_[Number(m[1]) - 1].comments.push(body.body);
      return ok({}, 201);
    }
    return ok({}, 404);
  }
  const path = at.pathname.replace(PRIVATE, "");
  const q = at.searchParams;
  const shown = (i) => ({ number: i.number, title: i.title, body: i.body, comments: i.comments.length, labels: i.labels.map((name) => ({ name })) });
  if (init.method === "GET" && path === "/issues") {
    const label = q.get("labels");
    return ok(issues.filter((i) => i.labels.includes(label)).slice(0, 1).map(shown));
  }
  if (init.method === "POST" && path === "/issues") {
    issues.push({ number: issues.length + 1, ...body, comments: [] });
    return ok({ number: issues.length }, 201);
  }
  let m = path.match(/^\/issues\/(\d+)\/comments$/);
  if (init.method === "POST" && m) {
    issues[Number(m[1]) - 1].comments.push(body.body);
    return ok({}, 201);
  }
  if (init.method === "GET" && m) return ok(issues[Number(m[1]) - 1].comments.map((c) => ({ body: c })));
  m = path.match(/^\/issues\/(\d+)\/labels$/);
  if (init.method === "POST" && m) {
    const i = issues[Number(m[1]) - 1];
    for (const l of body.labels) if (!i.labels.includes(l)) i.labels.push(l);
    return ok([], 200);
  }
  m = path.match(/^\/issues\/(\d+)$/);
  if (init.method === "GET" && m) return ok(shown(issues[Number(m[1]) - 1]));
  if (init.method === "PUT" && path.startsWith("/contents/")) {
    files.push(path);
    return ok({ content: { html_url: "https://github.example/" + path } }, 201);
  }
  return ok({}, 404);
};

const kv = new Map();
const env = { REPO: "editbrain-org/bug-notes", GITHUB_TOKEN: "t0ken", LIMITS: { get: async (k) => kv.get(k), put: async (k, v) => kv.set(k, v) } };
// What a Worker is handed to carry on with after it has answered: here, waited for.
const after = [];
const ctx = { waitUntil: (p) => after.push(p) };
const settled = async () => {
  while (after.length) await after.shift();
};
const post = async (note, ip = "10.0.0.1", e = env) => {
  const res = await worker.fetch(new Request("https://editbrain.org/bug-notes", { method: "POST", headers: { "content-type": "application/json", "cf-connecting-ip": ip }, body: JSON.stringify(note) }), e, ctx);
  await settled();
  return res;
};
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

// ---- The public draft
console.log("== a public issue is drafted, and filed only when the project says");
expect(issues.every((i) => !i.labels.includes("public draft")) && !open_.length, "with no public repository named, nothing is drafted");
const asked = [];
const full = {
  ...env,
  PUBLIC_REPO: "editbrain-org/editbrain",
  PUBLIC_TOKEN: "publ1c",
  HOOK_SECRET: "h00k",
  AI_MODEL: "a-model",
  AI: {
    run: async (model, input) => {
      asked.push({ model, said: input.messages[1].content, told: input.messages[0].content });
      return { response: "Title: The bin goes blank after a relink\n\nThe bin shows nothing once media is relinked, says sam@example.com.\n\nTo repeat:\n1. Relink.\n\nReported on: editbrain 0.1.4, Linux." };
    },
  },
  MAIL_URL: "https://mail.example/send",
  MAIL_TOKEN: "ma1l",
  MAIL_FROM: "editbrain <notes@example.com>",
};
const NOTE = [
  "# Bug note: the bin went blank",
  "",
  "the bin went blank after I relinked /home/sam/Films/MyFilm/day1 from \\\\edit2\\media and C:\\Users\\Sam\\Desktop; mail me at sam@example.com or see http://192.168.1.9/x",
  "",
  "- When: 2026-12-18 10:00:00",
  "- editbrain: 0.1.4",
  "- System: Linux-6.8; Python 3.12.16; Qt 6.12.0",
  "- Computer: Example Tower",
  "- Project: MyFilm (version 12, history step 3)",
  "- The keys were in: bin (bin-1)",
  "- Picture: one was kept",
  "",
  "## What led up to it",
  "",
  "```",
  "10:00:00  said   opened SecretReel for sam on edit1.local",
  "```",
  "",
  "## shell.log (its last 80 lines)",
  "",
  "```",
  "a line of the log",
  "```",
].join("\n");
let n = issues.length;
r = await (await post({ version: "0.1.4", title: "the bin went blank for Sam", text: NOTE, email: "sam@example.com", picture: "aGVsbG8=" }, "10.1.0.1", full)).json();
let mine = issues[n];
let d = mine.comments[0] || "";
expect(r.ok && issues.length === n + 1 && mine.body.includes("SecretReel") && mine.body.includes("From: sam@example.com"), "the private issue is the whole note, as before");
expect(asked.length === 1 && asked[0].model === "a-model", "the model is asked once, the one named");
const given = asked[0].said;
expect(/only when the note itself gives steps/.test(asked[0].told) && /left out whole/.test(asked[0].told) && /is a request, not a fault/.test(asked[0].told),
  "the model is told to leave out steps, Expected and Actual the note does not state, and that a request is not a fault");
expect(!/sam|Sam|MyFilm|SecretReel|edit1|edit2|192\.168|example\.com|\/home|Users|shell\.log|What led up|The keys were in|Picture:|a line of the log/.test(given),
  "what it is given has no name, path, address, project, log or picture line in it");
expect(given.includes("<path>") && given.includes("<email>") && given.includes("<address>") && given.includes("- System: Linux-6.8") && given.includes("- Computer: Example Tower") && given.includes("- editbrain: 0.1.4"),
  "paths and addresses are placeholders, and the version, system and machine's make are kept");
expect(mine.comments.length === 1 && d.startsWith("<!-- public draft -->") && mine.labels.includes("public draft") && d.includes("written by a-model"), "the draft is a comment on the private issue, which is labeled public draft");
expect(d.includes("\n\n---\n\nThe bin goes blank after a relink\n\n") && !d.includes("Title:") && !d.includes("sam@example.com") && d.includes("says <email>"),
  "its first line below the rule is the title, and an address the model wrote back is taken out again");
expect(d.includes("A picture came with the note. It is never made public") && !d.includes("github.example/"), "it says a picture came, and does not link it");
expect(!open_.length && !mails.length, "nothing is public yet, and nobody mailed");

n = issues.length;
await post({ version: "0.1.4", title: "typed", text: "the thing in /home/sam/x fails every time I press it\n\n- editbrain: 0.1.4\n- Project: MyFilm (version 2, history step 1)" }, "10.1.0.2", { ...full, AI: { run: async () => { throw new Error("down"); } } });
d = issues[n].comments[0] || "";
expect(d.includes("no model rewrote it") && d.includes("\n\n---\n\ntyped\n\nthe thing in <path> fails") && !d.includes("MyFilm") && !d.split("\n\n---\n\n")[1].includes("sam"), "with the model failing, the draft is the scrubbed note as it is");
n = issues.length;
await post({ version: "0.1.4", title: "typed again", text: "words enough to be a note" }, "10.1.0.2", { ...full, AI: undefined });
expect((issues[n].comments[0] || "").includes("no model rewrote it"), "and with no model bound");

const hooked = async (payload, { secret = "h00k", event = "issues", e = full } = {}) => {
  const raw = JSON.stringify(payload);
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const mac = [...new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(raw)))].map((x) => x.toString(16).padStart(2, "0")).join("");
  return worker.fetch(new Request("https://editbrain.org/bug-notes/hook", { method: "POST", headers: { "x-github-event": event, "x-hub-signature-256": "sha256=" + mac }, body: raw }), e, ctx);
};
const labeled = (number, name) => ({ action: "labeled", label: { name }, issue: { number }, repository: { full_name: "editbrain-org/bug-notes" } });
res = await hooked(labeled(mine.number, "publish"), { secret: "wrong" });
expect(res.status === 401 && !open_.length, "a hook not signed with the secret is refused");
res = await hooked(labeled(mine.number, "publish"), { e: { ...full, HOOK_SECRET: "" } });
expect(res.status === 401, "and any hook when no secret is set");
mine.labels.push("skip");
r = await (await hooked(labeled(mine.number, "skip"))).json();
expect(r.did === "nothing to do" && !open_.length, "the label skip files nothing");
r = await (await hooked(labeled(mine.number, "publish"))).json();
expect(r.did === "nothing to do" && !open_.length, "nor does a hook saying publish when the issue no longer has that label");
r = await (await hooked({ ...labeled(mine.number, "publish"), repository: { full_name: "someone/else" } })).json();
expect(r.did === "nothing to do", "nor one from another repository");

// The project changes the draft, then says publish.
mine.comments[0] = mine.comments[0].replace("The bin goes blank after a relink", "The bin goes blank after relinking media");
mine.labels.push("publish");
r = await (await hooked(labeled(mine.number, "publish"))).json();
expect(r.did === "published" && open_.length === 1 && open_[0].title === "The bin goes blank after relinking media" && open_[0].body.startsWith("The bin shows nothing once media is relinked") && !open_[0].body.includes("public draft"),
  "the label publish files the draft as it stands, the project's change in it");
expect(calls.some((c) => c[1] === PUBLIC + "/issues" && c[2] === "Bearer publ1c") && !/sam@|SecretReel|MyFilm|github\.example\/\/contents/.test(JSON.stringify(open_)), "with the public repository's token, and nothing of the note's own");
expect(mine.labels.includes("public-1") && mine.comments[mine.comments.length - 1].includes("Public issue: https://github.example/editbrain/issues/1") && mine.comments[mine.comments.length - 1].includes("was mailed the link"),
  "the two are linked: a label and a comment on the private issue");
expect(mails.length === 1 && mails[0].to === "sam@example.com" && mails[0].from === full.MAIL_FROM && mails[0].token === "Bearer ma1l" && mails[0].text.includes("https://github.example/editbrain/issues/1") && !mails[0].text.includes("SecretReel"),
  "the sender, who gave an address, is mailed the link and nothing else");
r = await (await hooked(labeled(mine.number, "publish"))).json();
expect(r.did === "nothing to do" && open_.length === 1 && mails.length === 1, "said again, it is not filed or mailed twice");

// A caught error, published, then sent again by someone else.
const fp2 = "abcdef012345";
n = issues.length;
await post({ version: "0.1.4", title: "an error", text: "error ValueError: x\n\n- System: Linux-6.8; Python 3.12.16", fingerprint: fp2, email: "who@example.com" }, "10.1.0.3", { ...full, MAIL_URL: "" });
const caught = issues[n];
caught.labels.push("publish");
r = await (await hooked(labeled(caught.number, "publish"), { e: { ...full, MAIL_URL: "" } })).json();
expect(r.did === "published" && open_.length === 2 && mails.length === 1 && caught.comments[caught.comments.length - 1].includes("was not mailed: send them the link"), "with no mail service set up nobody is mailed, and the private issue says the sender left an address");
// A mail host that speaks JMAP in place of the plain service.
const byJmap = { ...full, MAIL_URL: "", MAIL_JMAP: "https://jmap.example/session", MAIL_FROM: "notes@editbrain.example" };
n = issues.length;
await post({ version: "0.1.4", title: "the viewer froze", text: "# Bug note: the viewer froze\n\nit froze", email: "kim@example.com" }, "10.1.0.7", byJmap);
const frozen = issues[n];
frozen.labels.push("publish");
r = await (await hooked(labeled(frozen.number, "publish"), { e: byJmap })).json();
const letter = jmap.made[0] || {};
const sending = jmap.sent[0] || {};
expect(r.did === "published" && jmap.made.length === 1 && letter.to[0].email === "kim@example.com" && letter.from[0].email === "notes@editbrain.example" && letter.mailboxIds["mb-dr"] && letter.bodyValues.b.value.includes(`/issues/${open_.length}`) && frozen.comments[frozen.comments.length - 1].includes("was mailed the link"),
  "with a JMAP mail host the sender is mailed the link, the message made in Drafts");
expect(sending.create.s.emailId === "#m" && sending.create.s.identityId === "id-2" && sending.onSuccessUpdateEmail["#s"]["mailboxIds/mb-se"] === true && sending.onSuccessUpdateEmail["#s"]["mailboxIds/mb-dr"] === null,
  "it is sent as the identity for the address's domain, and moved to Sent");
jmap.identities = [{ id: "id-1", email: "someone@example.org" }];
n = issues.length;
await post({ version: "0.1.4", title: "the mixer hid", text: "# Bug note: the mixer hid\n\nit hid", email: "lee@example.com" }, "10.1.0.8", byJmap);
issues[n].labels.push("publish");
r = await (await hooked(labeled(issues[n].number, "publish"), { e: byJmap })).json();
expect(r.did === "published" && jmap.made.length === 1 && issues[n].comments[issues[n].comments.length - 1].includes("was not mailed: send them the link"), "with no identity for the address nothing is sent, the issue is still filed, and the private issue says to send the link");
await post({ version: "0.1.5", title: "the same error", text: "error ValueError: y for sam@example.com in /home/sam/x\n\n- System: Windows-11; Python 3.12.16\n- Project: Other (version 1, history step 1)", fingerprint: fp2 }, "10.1.0.4", full);
expect(issues.length === n + 1 && open_[1].comments.length === 1 && open_[1].comments[0] === "Reported again, from editbrain 0.1.5 on Windows-11; Python 3.12.16.", "sent again, it is said on the public issue too: the version and system alone");
n = issues.length;
await post({ version: "0.1.5", title: "another error", text: "error KeyError: z", fingerprint: "111111111111" }, "10.1.0.5", full);
await post({ version: "0.1.5", title: "another error", text: "error KeyError: z", fingerprint: "111111111111" }, "10.1.0.6", full);
expect(open_.length === 4 && open_.every((o) => o.comments.length <= 1) && issues[n].comments.filter((c) => c.startsWith("<!-- public draft -->")).length === 1, "one not published says nothing in public when sent again, and is drafted once");

// A draft someone emptied, and an issue with none.
n = issues.length;
await post({ version: "0.1.5", title: "to be emptied", text: "words enough to be a note" }, "10.1.0.7", full);
issues[n].comments[0] = issues[n].comments[0].split("\n\n---\n\n")[0] + "\n\n---\n\n";
issues[n].labels.push("publish");
r = await (await hooked(labeled(issues[n].number, "publish"))).json();
expect(r.did === "empty draft" && open_.length === 4 && issues[n].comments[issues[n].comments.length - 1].startsWith("Not published"), "a draft with no title or words is not filed, and the private issue says why");
issues[0].labels.push("publish");
r = await (await hooked(labeled(1, "publish"))).json();
expect(r.did === "no draft" && open_.length === 4 && issues[0].comments[issues[0].comments.length - 1].startsWith("Not published"), "nor an issue with no draft");

// ---- Said in a comment
console.log("== publish and skip said in a comment");
const said = (number, body, by = {}) => ({ action: "created", issue: { number }, comment: { body, author_association: "MEMBER", ...by }, sender: { type: by.type || "User" }, repository: { full_name: "editbrain-org/bug-notes" } });
n = issues.length;
await post({ version: "0.1.5", title: "for a comment", text: "words enough to be a note" }, "10.1.0.8", full);
let c1 = issues[n];
let had = open_.length;
r = await (await hooked(said(c1.number, "publish", { author_association: "NONE" }), { event: "issue_comment" })).json();
expect(r.did === "nothing to do" && open_.length === had, "a comment of publish from someone not of the project does nothing");
r = await (await hooked(said(c1.number, "publish", { type: "Bot" }), { event: "issue_comment" })).json();
expect(r.did === "nothing to do" && open_.length === had, "nor one from a program");
r = await (await hooked(said(c1.number, "I would publish this one"), { event: "issue_comment" })).json();
expect(r.did === "nothing to do" && open_.length === had, "nor a comment that only has the word in it");
r = await (await hooked(said(c1.number, " Publish.\n"), { event: "issue_comment" })).json();
expect(r.did === "published" && open_.length === had + 1 && c1.labels.includes("publish") && c1.labels.some((l) => l.startsWith("public-")), "the one word from the project files the draft, and the issue is labeled as if by hand");
r = await (await hooked(labeled(c1.number, "publish"))).json();
expect(r.did === "nothing to do" && open_.length === had + 1, "the label's own hook, coming after, files nothing more");
n = issues.length;
await post({ version: "0.1.5", title: "to skip", text: "words enough to be a note" }, "10.1.0.9", full);
r = await (await hooked(said(issues[n].number, "skip"), { event: "issue_comment" })).json();
expect(r.did === "skipped" && issues[n].labels.includes("skip") && open_.length === had + 1, "the word skip labels it and files nothing");

// ---- As a GitHub App
console.log("== the relay as a GitHub App");
const asApp = { ...full, GITHUB_TOKEN: "", PUBLIC_TOKEN: "", APP_ID: "4242", APP_KEY: appKeys.privateKey.export({ type: "pkcs1", format: "pem" }) };
calls.length = 0;
n = issues.length;
r = await (await post({ version: "0.1.5", title: "as the app", text: "words enough to be a note" }, "10.1.0.10", asApp)).json();
expect(r.ok && issues.length === n + 1 && issues[n].labels.includes("public draft"), "with the app's number and its key as GitHub gives it, a note is filed and drafted");
expect(calls.filter((c) => c[1].startsWith(PRIVATE + "/issues")).every((c) => c[2] === "Bearer app-private") && minted.length === 1, "its calls carry the app's token for that repository, asked for once");
issues[n].labels.push("publish");
had = open_.length;
r = await (await hooked(labeled(issues[n].number, "publish"), { e: asApp })).json();
expect(r.did === "published" && open_.length === had + 1 && calls.some((c) => c[1] === PUBLIC + "/issues" && c[2] === "Bearer app-public") && minted.length === 2, "and the public issue is filed with the app's token for the public repository");
r = await (await post({ version: "0.1.5", title: "as the app, PKCS#8", text: "words enough to be a note" }, "10.1.0.11", { ...asApp, APP_KEY: appKeys.privateKey.export({ type: "pkcs8", format: "pem" }).replace(/\n/g, "\\n") })).json();
expect(r.ok && minted.length === 2, "the key in the other form, its line ends written out, serves too; the token is still good and not asked for again");
const otherKey = generateKeyPairSync("rsa", { modulusLength: 2048 }).privateKey.export({ type: "pkcs1", format: "pem" });
const res2 = await worker.fetch(new Request("https://editbrain.org/bug-notes?fingerprint=0123456789ab"), { ...asApp, REPO: "editbrain-org/other-notes", APP_KEY: otherKey }, ctx);
expect(res2.status === 502, "a key that is not the app's is refused by GitHub, and said as GitHub failing");

res = await worker.fetch(new Request("https://editbrain.org/bug-notes/hook"), full, ctx);
expect(res.status === 405, "the hook is only posted to");

res = await worker.fetch(new Request("https://editbrain.org/elsewhere"), env);
expect(res.status === 404, "nothing else is answered");
globalThis.fetch = async () => new Response("no", { status: 500 });
res = await post({ title: "GitHub down", text: "words" }, "10.0.0.5");
r = await res.json();
expect(res.status === 502 && !r.ok && !JSON.stringify(r).includes("t0ken") && !JSON.stringify(r).includes("GitHub answered"), "GitHub failing is said plainly, with nothing of the relay's own shown");

console.log(failed ? `bug relay: FAIL (${failed})` : "bug relay: PASS");
process.exit(failed ? 1 : 0);
