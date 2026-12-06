// The bug-note relay (docs/bug-notes.md): editbrain posts a cleaned bug note here, and it
// is filed as an issue in a repository only the project reads. It holds the one secret
// (a GitHub token), so no copy of editbrain has to.
//
//   POST /bug-notes   {version, build, title, text, fingerprint, email, picture?}
//                     -> {ok, known} or {ok: false, said}
//   GET  /bug-notes?fingerprint=<12 hex>  -> {known}
//
// A note with a fingerprint (an error editbrain caught itself) is added, as a comment, to
// the issue that already has that fingerprint, if there is one: `known` is how many have
// sent it, this one counted.
//
// Bound to it (wrangler.toml, and `wrangler secret put`): REPO ("owner/name"),
// GITHUB_TOKEN (issues and contents, read and write, on that repository alone), and,
// optionally, LIMITS (a KV namespace: without it nothing limits how often one address posts).

const MOST_TEXT = 200_000; // characters of a note
const MOST_PICTURE = 9_000_000; // characters of its picture, base64 (about 6.5 MB)
const MOST_AN_HOUR = 12; // notes from one address

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

async function github(env, method, path, body) {
  const r = await fetch(`https://api.github.com/repos/${env.REPO}${path}`, {
    method,
    headers: {
      authorization: `Bearer ${env.GITHUB_TOKEN}`,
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

async function take(env, request) {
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
    return json({ ok: true, known: there.comments + 2 });
  }
  await github(env, "POST", "/issues", { title, body, labels: fingerprint ? ["bug note", "fp-" + fingerprint] : ["bug note"] });
  return json({ ok: true, known: 1 });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname.replace(/\/+$/, "") !== "/bug-notes") return json({ ok: false, said: "nothing is here" }, 404);
    try {
      if (request.method === "POST") return await take(env, request);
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
