// The bug-note relay (docs/bug-notes.md): editbrain posts a cleaned bug note here, and it
// is filed as an issue in a repository only the project reads. It holds the secrets (a
// GitHub token, the hook's), so no copy of editbrain has to.
//
//   POST /bug-notes   {version, build, title, text, fingerprint, email, picture?}
//                     -> {ok, known} or {ok: false, said}
//   GET  /bug-notes?fingerprint=<12 hex>  -> {known}
//   POST /bug-notes/hook   GitHub's webhook of the notes' repository (issues, labeled)
//
// A note with a fingerprint (an error editbrain caught itself) is added, as a comment, to
// the issue that already has that fingerprint, if there is one: `known` is how many have
// sent it, this one counted.
//
// A public issue is drafted for each new note, and filed only when the project says so.
// The note is scrubbed by fixed rules (scrub), rewritten as an issue by a model that runs
// at the relay's own host (AI), and the draft put on the private issue as a comment, with
// the label `public draft`. The label `publish` on that issue files the draft, as it then
// stands, in PUBLIC_REPO, links the two, and mails the sender the link if they gave an
// address and mail is set up. Nothing is made public any other way, and a picture never.
//
// The same is said by a comment of the one word `publish` (or `skip`) on the private
// issue, from someone of the project: a reply is easier than a label on a phone.
//
// The relay writes to GitHub as a GitHub App when APP_ID and APP_KEY are set (the app's
// number and its private key, as GitHub gives it), and otherwise with the tokens below. As
// an app what it files is not written by a person's account, so GitHub tells the project's
// people of it: nobody is notified of what their own account did.
//
// Bound to it (wrangler.toml, and `wrangler secret put`): REPO ("owner/name"),
// GITHUB_TOKEN (issues and contents, read and write, on that repository alone), and,
// optionally: LIMITS (a KV namespace: without it nothing limits how often one address
// posts); AI (Workers AI) and AI_MODEL, without which the draft is the scrubbed note as
// it is; PUBLIC_REPO, PUBLIC_TOKEN (issues, read and write, on it) and HOOK_SECRET (the
// webhook's), without which nothing is drafted or published; MAIL_URL, MAIL_TOKEN and
// MAIL_FROM (a mail service taking {from, to, subject, text} as JSON), without which
// nobody is mailed.

const MOST_TEXT = 200_000; // characters of a note
const MOST_PICTURE = 9_000_000; // characters of its picture, base64 (about 6.5 MB)
const MOST_AN_HOUR = 12; // notes from one address

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

// ---- Who the relay is to GitHub

const b64url = (bytes) => btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const der = (tag, ...parts) => {
  const body = parts.flatMap((p) => [...p]);
  const n = body.length;
  const len = n < 128 ? [n] : n < 256 ? [0x81, n] : n < 65536 ? [0x82, n >> 8, n & 255] : [0x83, n >> 16, (n >> 8) & 255, n & 255];
  return new Uint8Array([tag, ...len, ...body]);
};

// The app's private key, as GitHub gives it (PKCS#1, "BEGIN RSA PRIVATE KEY") or already
// as PKCS#8 ("BEGIN PRIVATE KEY"), which is the one a Worker can sign with.
async function appKey(pem) {
  const text = String(pem).replace(/\\n/g, "\n");
  const raw = Uint8Array.from(atob(text.replace(/-----[^-]+-----/g, "").replace(/\s+/g, "")), (c) => c.charCodeAt(0));
  const rsa = [0x30, 0x0d, 0x06, 0x09, 0x2a, 0x86, 0x48, 0x86, 0xf7, 0x0d, 0x01, 0x01, 0x01, 0x05, 0x00]; // rsaEncryption
  const pkcs8 = /BEGIN RSA PRIVATE KEY/.test(text) ? der(0x30, [0x02, 0x01, 0x00], rsa, der(0x04, raw)) : raw;
  return crypto.subtle.importKey("pkcs8", pkcs8, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["sign"]);
}

const TOKENS = new Map(); // repo -> {token, until}: an app's token for a repository lasts an hour

async function appToken(env, repo) {
  const kept = TOKENS.get(repo);
  if (kept && kept.until > Date.now() + 60_000) return kept.token;
  const now = Math.floor(Date.now() / 1000);
  const enc = (o) => b64url(new TextEncoder().encode(JSON.stringify(o)));
  const head = `${enc({ alg: "RS256", typ: "JWT" })}.${enc({ iat: now - 60, exp: now + 540, iss: String(env.APP_ID) })}`;
  const sig = new Uint8Array(await crypto.subtle.sign("RSASSA-PKCS1-v1_5", await appKey(env.APP_KEY), new TextEncoder().encode(head)));
  const as = { authorization: `Bearer ${head}.${b64url(sig)}`, accept: "application/vnd.github+json", "user-agent": "editbrain-bug-relay", "x-github-api-version": "2022-11-28" };
  let r = await fetch(`https://api.github.com/repos/${repo}/installation`, { method: "GET", headers: as });
  if (!r.ok) throw new Error(`GitHub answered ${r.status} when asked where the app is installed`);
  const { id } = await r.json();
  r = await fetch(`https://api.github.com/app/installations/${id}/access_tokens`, { method: "POST", headers: as });
  if (!r.ok) throw new Error(`GitHub answered ${r.status} when asked for the app's token`);
  const got = await r.json();
  TOKENS.set(repo, { token: got.token, until: Date.parse(got.expires_at) || Date.now() + 3_000_000 });
  return got.token;
}

// What the relay signs its calls about this repository with.
async function tokenFor(env, repo) {
  if (env.APP_ID && env.APP_KEY) return appToken(env, repo);
  return repo === env.PUBLIC_REPO && repo !== env.REPO ? env.PUBLIC_TOKEN || env.GITHUB_TOKEN : env.GITHUB_TOKEN;
}

async function github(env, method, path, body, repo = env.REPO) {
  const r = await fetch(`https://api.github.com/repos/${repo}${path}`, {
    method,
    headers: {
      authorization: `Bearer ${await tokenFor(env, repo)}`,
      accept: "application/vnd.github+json",
      "user-agent": "editbrain-bug-relay",
      "x-github-api-version": "2022-11-28",
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`GitHub answered ${r.status} to ${method} ${path}`);
  return r.status === 204 ? null : r.json();
}

// The issue that has this fingerprint, if any.
async function issueOf(env, fingerprint) {
  if (!/^[0-9a-f]{12}$/.test(fingerprint || "")) return null;
  const found = await github(env, "GET", `/issues?state=all&per_page=1&labels=${encodeURIComponent("fp-" + fingerprint)}`);
  return found.length ? found[0] : null;
}

// Whether this address may post another note this hour.
async function allowed(env, request) {
  if (!env.LIMITS) return true;
  const who = request.headers.get("cf-connecting-ip") || "unknown";
  const key = `${who}:${Math.floor(Date.now() / 3_600_000)}`;
  const n = parseInt((await env.LIMITS.get(key)) || "0", 10);
  if (n >= MOST_AN_HOUR) return false;
  await env.LIMITS.put(key, String(n + 1), { expirationTtl: 7200 });
  return true;
}

function words(note, pictureUrl) {
  const head = [
    `editbrain ${note.version || "?"}${note.build ? ` (${note.build})` : ""}`,
    note.email ? `From: ${note.email}` : "No email given.",
    pictureUrl ? `Picture: ${pictureUrl}` : "No picture sent.",
  ];
  return head.join("\n") + "\n\n---\n\n" + note.text;
}

async function take(env, request, ctx) {
  if (!(request.headers.get("content-type") || "").startsWith("application/json")) {
    return json({ ok: false, said: "a note is posted as JSON" }, 415);
  }
  let note;
  try {
    note = await request.json();
  } catch {
    return json({ ok: false, said: "the note could not be read" }, 400);
  }
  const text = typeof note.text === "string" ? note.text : "";
  if (!text.trim()) return json({ ok: false, said: "the note is empty" }, 400);
  if (text.length > MOST_TEXT) return json({ ok: false, said: "the note is too long" }, 413);
  const picture = typeof note.picture === "string" ? note.picture : "";
  if (picture.length > MOST_PICTURE) return json({ ok: false, said: "the picture is too big: send the note without it" }, 413);
  if (picture && !/^[A-Za-z0-9+/=]+$/.test(picture)) return json({ ok: false, said: "the picture could not be read" }, 400);
  if (!(await allowed(env, request))) {
    return json({ ok: false, said: "too many notes from here: try again in a while" }, 429);
  }
  const title = (typeof note.title === "string" && note.title.trim() ? note.title.trim() : "(nothing typed)").slice(0, 120);
  const fingerprint = /^[0-9a-f]{12}$/.test(note.fingerprint || "") ? note.fingerprint : "";
  const clean = {
    version: String(note.version || "").slice(0, 40),
    build: String(note.build || "").slice(0, 40),
    email: String(note.email || "").slice(0, 200),
    text,
  };
  let pictureUrl = "";
  if (picture) {
    const name = `pictures/${new Date().toISOString().replace(/[:.]/g, "-")}-${crypto.randomUUID().slice(0, 8)}.png`;
    const put = await github(env, "PUT", `/contents/${name}`, { message: `Picture of a bug note: ${title}`, content: picture });
    pictureUrl = put.content.html_url;
  }
  const body = words(clean, pictureUrl);
  const there = fingerprint ? await issueOf(env, fingerprint) : null;
  if (there) {
    await github(env, "POST", `/issues/${there.number}/comments`, { body: `**${title}**\n\n${body}` });
    later(ctx, again(env, there, clean));
    return json({ ok: true, known: there.comments + 2 });
  }
  const made = await github(env, "POST", "/issues", { title, body, labels: fingerprint ? ["bug note", "fp-" + fingerprint] : ["bug note"] });
  later(ctx, draft(env, made.number, title, text, !!pictureUrl));
  return json({ ok: true, known: 1 });
}

// Done after the sender is answered, and never their concern if it fails.
function later(ctx, work) {
  const quiet = work.catch((e) => console.error(e));
  if (ctx && ctx.waitUntil) ctx.waitUntil(quiet);
}

// ---- The public draft

const DRAFT = "<!-- public draft -->";
const RULE = "\n\n---\n\n";
const DROPPED = /^- (Project|The keys were in|Picture): /; // a note's own lines that say whose it is, or nothing of use

// A note with what says whose it is taken out, by rules alone: the log, what was chosen
// and everything else under a heading dropped whole; of its list, the lines in DROPPED;
// then addresses, paths, and the names those paths and the note's Project line gave away.
function scrub(text) {
  let t = String(text || "").replace(/\r/g, "");
  const names = new Set();
  for (const m of t.matchAll(/(?:\/home\/|\/Users\/|[A-Za-z]:\\Users\\|\/media\/|\/run\/media\/)([^\/\\\s"'<>]+)/g)) names.add(m[1]);
  for (const m of t.matchAll(/\\\\([A-Za-z0-9._-]+)\\/g)) names.add(m[1]);
  for (const m of t.matchAll(/^- Project: (.+?) \(version /gm)) names.add(m[1]);
  for (const m of t.matchAll(/\b([A-Za-z0-9-]+)\.(?:local|lan)\b/g)) names.add(m[1]);
  const cut = t.search(/^## /m);
  if (cut >= 0) t = t.slice(0, cut);
  t = t
    .split("\n")
    .filter((line) => !DROPPED.test(line))
    .join("\n");
  t = t
    .replace(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g, "<email>")
    .replace(/\b(?:https?|smb|afp|nfs|file):\/\/[^\s)>"']+/g, (u) => (/^https:\/\/(github\.com\/editbrain-org\/editbrain|editbrain\.org)\b/.test(u) ? u : "<address>"))
    .replace(/\\\\[^\s"'<>]+/g, "<path>")
    .replace(/\b[A-Za-z]:\\[^\s"'<>]*/g, "<path>")
    .replace(/(^|[\s"'(=:])~?(?:\/[^\/\s"'<>()]+){2,}\/?/g, "$1<path>")
    .replace(/\b(?:\d{1,3}\.){3}\d{1,3}\b/g, "<address>")
    .replace(/\b(?:[0-9A-Fa-f]{1,4}:){4,7}[0-9A-Fa-f]{1,4}\b/g, "<address>")
    .replace(/\b[A-Za-z0-9-]+\.(?:local|lan)\b/g, "<machine>");
  for (const name of [...names].sort((a, b) => b.length - a.length)) {
    if (name.length < 3 || /^<.*>$/.test(name)) continue;
    t = t.replace(new RegExp(name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi"), "<name>");
  }
  return t.replace(/\n{3,}/g, "\n\n").trim();
}

const ASKED = `You turn a bug note sent by a user of editbrain, a film editing application, into an issue for its public tracker.
Use only what the note says. Do not guess, and do not add advice or a fix of your own.
Leave out anything that says whose it is: names of people, machines, projects, films and files, addresses, paths. Keep placeholders such as <path> as they are.
Answer with the issue alone, in Markdown, in this shape:
the first line a title of at most 90 characters, with no "Title:" before it and no #;
then a blank line; then what goes wrong or what is asked for, in the note's own meaning;
then "To repeat:" and numbered steps, only when the note itself gives steps;
then "Expected:" and "Actual:", only when the note itself says what was expected and what happened instead;
then a last line "Reported on:" with the editbrain version and the system.
Put a blank line between the parts.
Never work out a step, an Expected or an Actual from the rest of the note: a part the note does not state is left out whole, heading and all.
A note that asks for something new or different is a request, not a fault: say what is asked, with no To repeat, Expected or Actual, and do not say that something fails unless the note says it does.`;

// The scrubbed note as an issue: the model's words, or the note as it is when there is
// no model or it fails. Scrubbed again, since a model may put back what it was not given.
async function rewritten(env, title, text) {
  // The title with the note, so a name the note's paths gave away is taken out of it too.
  const plain = scrub(`${title}\n\n${String(text).replace(/^# Bug note: .*\n+/, "")}`);
  if (!env.AI) return { text: plain, by: "" };
  try {
    const model = env.AI_MODEL || "@cf/meta/llama-3.3-70b-instruct-fp8-fast";
    const got = await env.AI.run(model, { messages: [{ role: "system", content: ASKED }, { role: "user", content: plain }], max_tokens: 1200 });
    const said = scrub(String((got && got.response) || "").replace(/^\s*(?:#+\s*|\*\*Title:?\*\*:?\s*|Title:\s*)/i, ""));
    if (said.split("\n")[0].trim() && said.length > 40) return { text: said, by: model };
  } catch (e) {
    console.error(e);
  }
  return { text: plain, by: "" };
}

// The draft put on a new note's private issue, for the project to read, change and publish.
async function draft(env, number, title, text, pictured) {
  if (!env.PUBLIC_REPO) return;
  const { text: issue, by } = await rewritten(env, title, text);
  const [first, ...rest] = issue.split("\n");
  const head = [
    DRAFT,
    `**Public draft** for ${env.PUBLIC_REPO}${by ? `, written by ${by} from the note with names, paths and its log taken out` : ": the note with names, paths and its log taken out (no model rewrote it)"}.`,
    "Change this comment as you like, below the line: its first line is the title. Then label this issue `publish` to file it, or `skip` to keep the note private; a comment of that one word does the same. Nothing is public until then.",
    pictured ? "A picture came with the note. It is never made public: add it to the public issue by hand if it shows nothing private." : "",
  ];
  const body = head.filter(Boolean).join("\n\n") + RULE + `${first.trim().slice(0, 120)}\n\n${rest.join("\n").trim()}`;
  await github(env, "POST", `/issues/${number}/comments`, { body });
  await github(env, "POST", `/issues/${number}/labels`, { labels: ["public draft"] });
}

// The public issue of a private one, from its label `public-<number>`: 0 for none.
const publicOf = (issue) => {
  for (const l of issue.labels || []) {
    const m = /^public-(\d+)$/.exec(typeof l === "string" ? l : l.name || "");
    if (m) return Number(m[1]);
  }
  return 0;
};

// The same error sent again: said on its public issue too, once that is published. Only
// the version and the system go, which the rules above leave nothing private in.
async function again(env, there, note) {
  const number = publicOf(there);
  if (!number || !env.PUBLIC_REPO) return;
  const system = /^- System: (.+)$/m.exec(scrub(note.text));
  await github(env, "POST", `/issues/${number}/comments`, { body: `Reported again, from editbrain ${note.version || "?"}${system ? ` on ${system[1]}` : ""}.` }, env.PUBLIC_REPO);
}

// Mail by JMAP (RFC 8621), which mail hosts such as Fastmail speak: the message is made
// in Drafts, submitted, and moved to Sent, as a mail program would.
async function jmapMail(env, to, subject, text) {
  const headers = { authorization: `Bearer ${env.MAIL_TOKEN || ""}`, "content-type": "application/json" };
  const call = async (url, calls) => {
    const r = await fetch(url, { method: "POST", headers, body: JSON.stringify({ using: ["urn:ietf:params:jmap:core", "urn:ietf:params:jmap:mail", "urn:ietf:params:jmap:submission"], methodCalls: calls }) });
    if (!r.ok) throw new Error(`the mail service answered ${r.status}`);
    return (await r.json()).methodResponses || [];
  };
  const s = await fetch(env.MAIL_JMAP, { headers });
  if (!s.ok) throw new Error(`the mail service answered ${s.status}`);
  const session = await s.json();
  const accountId = (session.primaryAccounts || {})["urn:ietf:params:jmap:submission"] || (session.primaryAccounts || {})["urn:ietf:params:jmap:mail"];
  if (!accountId || !session.apiUrl) throw new Error("the mail service gave no account to send from");
  const found = await call(session.apiUrl, [["Mailbox/get", { accountId, ids: null, properties: ["role"] }, "m"], ["Identity/get", { accountId, ids: null }, "i"]]);
  const list = (tag) => ((found.find((x) => x[2] === tag && !/error/.test(x[0])) || [0, {}])[1].list || []);
  const drafts = list("m").find((m) => m.role === "drafts");
  const sent = list("m").find((m) => m.role === "sent");
  const from = env.MAIL_FROM.toLowerCase();
  // The identity for that very address, or one for its whole domain (*@domain).
  const identity = list("i").find((i) => String(i.email).toLowerCase() === from) || list("i").find((i) => String(i.email).toLowerCase() === `*@${from.split("@")[1]}`);
  if (!drafts || !identity) throw new Error(`the mail service has no ${drafts ? `sending identity for ${env.MAIL_FROM}` : "Drafts folder"}`);
  const done = await call(session.apiUrl, [
    ["Email/set", { accountId, create: { m: { mailboxIds: { [drafts.id]: true }, keywords: { $draft: true }, from: [{ name: "editbrain", email: env.MAIL_FROM }], to: [{ email: to }], subject, bodyValues: { b: { value: text } }, textBody: [{ partId: "b", type: "text/plain" }] } } }, "e"],
    ["EmailSubmission/set", {
      accountId,
      create: { s: { emailId: "#m", identityId: identity.id } },
      ...(sent ? { onSuccessUpdateEmail: { "#s": { [`mailboxIds/${drafts.id}`]: null, [`mailboxIds/${sent.id}`]: true, "keywords/$draft": null } } } : { onSuccessDestroyEmail: ["#s"] }),
    }, "s"],
  ]);
  const made = done.find((x) => x[0] === "EmailSubmission/set");
  if (!made || !made[1].created || !made[1].created.s) throw new Error("the mail service did not send it");
  return true;
}

async function mail(env, to, subject, text) {
  if (!env.MAIL_FROM || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(to)) return false;
  if (env.MAIL_JMAP) return jmapMail(env, to, subject, text);
  if (!env.MAIL_URL) return false;
  const r = await fetch(env.MAIL_URL, {
    method: "POST",
    headers: { authorization: `Bearer ${env.MAIL_TOKEN || ""}`, "content-type": "application/json" },
    body: JSON.stringify({ from: env.MAIL_FROM, to, subject, text }),
  });
  if (!r.ok) throw new Error(`the mail service answered ${r.status}`);
  return true;
}

// The draft on this private issue filed in public, as it stands now.
async function publish(env, issue) {
  if (!env.PUBLIC_REPO || publicOf(issue)) return "nothing to do";
  const comments = await github(env, "GET", `/issues/${issue.number}/comments?per_page=100`);
  const found = comments.filter((c) => (c.body || "").startsWith(DRAFT)).pop();
  const say = (body) => github(env, "POST", `/issues/${issue.number}/comments`, { body });
  if (!found) {
    await say("Not published: this note has no public draft. Write one as a comment starting with `<!-- public draft -->`, a line of `---`, then the title and the issue, and label it `publish` again.");
    return "no draft";
  }
  const at = found.body.indexOf(RULE);
  const [first, ...rest] = (at < 0 ? "" : found.body.slice(at + RULE.length)).replace(/\r/g, "").trim().split("\n");
  const title = (first || "").replace(/^#+\s*/, "").trim();
  const body = rest.join("\n").trim();
  if (!title || !body) {
    await say("Not published: the draft needs a title on its first line below the `---`, and the issue's words under it.");
    return "empty draft";
  }
  const made = await github(env, "POST", "/issues", { title: title.slice(0, 200), body }, env.PUBLIC_REPO);
  await github(env, "POST", `/issues/${issue.number}/labels`, { labels: [`public-${made.number}`] });
  const to = /^From: (\S+@\S+)$/m.exec(issue.body || "");
  let mailed = false;
  if (to) {
    try {
      mailed = await mail(env, to[1], "Your editbrain bug note is now a public issue",
        `Thank you for the bug note you sent from editbrain.\n\nIt is now on the public list, where you can follow it:\n${made.html_url}\n\nOnly a description of the problem is there: your note itself, its log and any picture stay private.\n`);
    } catch (e) {
      console.error(e);
    }
  }
  await say(`Public issue: ${made.html_url}${to ? (mailed ? "\n\nThe sender was mailed the link." : "\n\nThe sender left an address and was not mailed: send them the link.") : ""}`);
  return "published";
}

// GitHub's signature of what it posted, under the hook's secret.
async function signed(env, request, raw) {
  const given = /^sha256=([0-9a-f]{64})$/.exec(request.headers.get("x-hub-signature-256") || "");
  if (!env.HOOK_SECRET || !given) return false;
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(env.HOOK_SECRET), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(raw)));
  const hex = [...mac].map((b) => b.toString(16).padStart(2, "0")).join("");
  let differ = 0;
  for (let k = 0; k < hex.length; k++) differ |= hex.charCodeAt(k) ^ given[1].charCodeAt(k);
  return differ === 0;
}

async function hook(env, request) {
  const raw = await request.text();
  if (!(await signed(env, request, raw))) return json({ ok: false, said: "not signed by the hook" }, 401);
  let sent;
  try {
    sent = JSON.parse(raw);
  } catch {
    return json({ ok: false, said: "could not be read" }, 400);
  }
  if (!sent.repository || sent.repository.full_name !== env.REPO || !sent.issue) return json({ ok: true, did: "nothing to do" });
  const event = request.headers.get("x-github-event");
  const number = sent.issue.number;
  // Said in a comment: the one word, from a person of the project (not the relay's own).
  if (event === "issue_comment" && sent.action === "created" && sent.comment) {
    const word = String(sent.comment.body || "").trim().toLowerCase().replace(/[.!]$/, "");
    const theirs = ["OWNER", "MEMBER", "COLLABORATOR"].includes(sent.comment.author_association) && (!sent.sender || sent.sender.type === "User");
    if (!theirs || (word !== "publish" && word !== "skip")) return json({ ok: true, did: "nothing to do" });
    if (word === "skip") {
      await github(env, "POST", `/issues/${number}/labels`, { labels: ["skip"] });
      return json({ ok: true, did: "skipped" });
    }
    // Filed first, labeled after: the label's own hook then finds it published.
    const did = await publish(env, await github(env, "GET", `/issues/${number}`));
    await github(env, "POST", `/issues/${number}/labels`, { labels: ["publish"] });
    return json({ ok: true, did });
  }
  if (event !== "issues" || sent.action !== "labeled" || !sent.label || sent.label.name !== "publish") return json({ ok: true, did: "nothing to do" });
  // The issue as it is now, not as the hook said: the label may have gone, or one been added.
  const issue = await github(env, "GET", `/issues/${number}`);
  if (!(issue.labels || []).some((l) => l.name === "publish")) return json({ ok: true, did: "nothing to do" });
  return json({ ok: true, did: await publish(env, issue) });
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname.replace(/\/+$/, "");
    if (path !== "/bug-notes" && path !== "/bug-notes/hook") return json({ ok: false, said: "nothing is here" }, 404);
    try {
      if (path === "/bug-notes/hook") return request.method === "POST" ? await hook(env, request) : json({ ok: false, said: "the hook is posted to" }, 405);
      if (request.method === "POST") return await take(env, request, ctx);
      if (request.method === "GET") {
        const there = await issueOf(env, url.searchParams.get("fingerprint"));
        return json({ known: there ? there.comments + 1 : 0 });
      }
      return json({ ok: false, said: "a note is posted, or a fingerprint asked about" }, 405);
    } catch (e) {
      // What went wrong is the relay's to know, not the sender's.
      console.error(e);
      return json({ ok: false, said: "the relay could not file it just now: try again in a while" }, 502);
    }
  },
};
