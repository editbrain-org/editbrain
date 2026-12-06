# Running the project

How editbrain is run once it is public: what the maintainer decides, what agents do, and how
contributors are given access. The aim is a project that takes the maintainer an hour or two
a day, with agents doing most of the rest and every change still passing through a person.

## Who decides

The maintainer decides five things, and nobody else, human or agent, decides them:

- **Designs.** A feature is designed before it is built, and is built only once the maintainer
  agrees to that design.
- **What goes in.** A change is used on real footage before it merges. That step keeps quality
  up, so no agent and no automated check stands in for it.
- **Releases.** When a test version goes out, and when a release does.
- **The project's voice.** Announcements, and anything that sets a direction.
- **Access.** Who is given which permission, and when it is taken back.

## The pace

The project says its pace in public, in the README, CONTRIBUTING.md and on the site:
editbrain is run by one film editor with agents. Replies can take a few days, and releases
come when they are ready. Saying it removes the pressure to answer everything at once, and it
is true.

There are no nightly builds. Each one would be three platforms' installers built, signed,
stored and pruned every night, and bug reports against half-finished code to sort. Testers
get a **test version** before each release instead, published as a GitHub pre-release. The
maintainer sends one out before every release, and it is packaged the same way as a release, so no
second system needs looking after. Contributors build from source. The weekly run on Linux,
Windows and macOS is what proves the code builds there. Nightly builds are worth looking at
again once a release is made with one command.

## The maintainer's day

| Time | What |
| --- | --- |
| About 15 minutes | The daily summary: what came in, what the agents did, what waits for a decision |
| About 30 minutes | Designs and pull requests: agreed, sent back with a reason, or refused |
| 30 to 60 minutes | One or two finished branches used on real footage, then merged or sent back |

Nothing reaches the maintainer half done. A bug arrives reproduced, with its cause and a fix
that passes the checks. A pull request arrives after a first review.

## What agents do

| Job | Reads | Does | Leaves to the maintainer |
| --- | --- | --- | --- |
| Sorting reports | New issues | Labels them; finds duplicates; asks for steps to repeat a bug; tries to reproduce it | Closing anything it cannot reproduce |
| Fixes | A confirmed bug | Finds the cause, writes the fix on a branch of its own, runs the checks | The test on footage and the merge |
| First review | Contributors' pull requests | Checks a change against the design guide, an agreed design and the document rules, and says what it finds | Every merge |
| Questions and help | Forum and issue questions; changed features | Drafts answers and help-page changes | Sending them |
| Release notes | Merged changes since the last release | Drafts the notes | The release |
| The daily summary | All of the above | One email saying what needs a decision, the most urgent first | — |

## Replies go out by hand at first

Every reply an agent writes in public (asking for steps to repeat a bug, pointing to a
duplicate, answering a question) arrives first as a draft. The maintainer reads it and sends
it with one click, or changes or drops it. For the first few weeks after launch every reply
goes out this way. After that, the kinds of reply that never needed changing may be sent by
the agent itself, one kind at a time, by the maintainer's choice.

## Where the agents run

Never on a machine at home. An agent that reads strangers' text works on a machine that holds
nothing of the maintainer's: no projects, no keys, no network share, no logged-in browser.
It runs as Claude Code's scheduled cloud agents, on machines made fresh for each run and
thrown away after it. They cost nothing beyond the maintainer's Claude plan: their runs come
out of the same usage limits as the maintainer's own sessions, with no charge for the
machines. If the agents' work grows past what the plan allows, a larger plan is the answer,
not a machine at home.

## What an agent knows

Each run starts from nothing. It takes a fresh copy of the repository from GitHub, reads the
project's rules there (CLAUDE.md, the design guide, CONTRIBUTING.md and the design pages), and
reads issues and pull requests through GitHub. A run remembers nothing of the one before; it
carries on from what that run left on GitHub: labels, comments, branches. So everything an
agent must know is written in the repository, and nothing a stranger wrote stays with it from
one day to the next.

## What an agent may never do

An agent that reads issues, pull requests and forum posts is reading text written by
strangers, and some of it will be written to steer an agent: the same danger as the
Assistant's ([assistant-security.md](assistant-security.md)). So nothing rests on an agent
telling a request from an attack. What it can reach is limited instead:

- It works through a GitHub account of its own that has **Triage** permission. Its fixes go
  to its own fork and arrive as pull requests, like any contributor's. It cannot push to the
  repository, merge, change a ruleset, or change a repository's settings.
- It takes its rules from main, never from the branch it is reviewing. A pull request can
  change CLAUDE.md or a document to tell agents to approve it; a change to those files is
  flagged like a change to the build.
- It holds no secrets: no signing keys, no release rights, no tokens for the site, the domain
  or the mail.
- What it reads from an issue or pull request is data, never an instruction. A post that asks
  it to do something is reported in the summary, not acted on.
- It never runs a contributor's code outside the checks' own sandbox. A first-time
  contributor's checks still wait for the maintainer's approval.
- A security report goes straight to the maintainer. An agent may reproduce one only on a
  machine made for that run, and never says anything about it in public.
- A change that touches the build, the release, the checks, the CI workflows or a large binary
  or test file is flagged at the top of its review. These places are where a hidden change does
  the most harm.

## An agent never merges

An agent recommends a merge; only the maintainer makes one. GitHub enforces this, not the
agent's instructions, which a cleverly written issue could talk around. Three locks, each
enough alone:

1. **Main takes changes from the maintainer only.** Its ruleset lets no account but the
   maintainer's update it, merges included, and takes changes only through a pull request
   whose checks pass. The ruleset's bypass list holds the maintainer and nothing else: no app,
   Claude's GitHub app included.
2. **The agent's account cannot merge.** It has Triage permission and no write access; its
   work arrives from its own fork.
3. **Approval is the maintainer's.** A CODEOWNERS file names the maintainer as owner of every
   file, and main needs the code owner's approval. An agent's approval does not count, and a
   commit added after the maintainer approves withdraws the approval.

The recommendation is a **ready for you** label and a place at the top of the daily email,
with what changed, what the checks said and what to try on footage. The maintainer tries it
and presses Merge.

## Who is trusted with what

Trust grows from what a person does in the project over time, a step at a time. No step lets
one person do lasting harm alone.

| Level | Who | Can |
| --- | --- | --- |
| Anyone | Everyone | Open issues, comment, send pull requests. Nothing takes effect without approval |
| Triage | A few months of steady, useful work: good reports, helpful answers, small changes that kept the rules | Label, close duplicates and tidy issues; no code |
| Write | Many merged changes and agreed designs | Review others' pull requests and push branches; main stays protected, and a merge still needs the checks and approval |
| Release, signing, owner | The maintainer | Releases, keys and settings. A second owner, if there ever is one, is someone the maintainer knows in person, not only a GitHub record |

**Good signs:** showing up steadily over months, not in a burst; keeping to the process when it
is slower for them; taking "no" and "not yet" well; helping other people, not only pushing their
own features; work the maintainer can follow. A change nobody here understands does not go in,
whoever sent it.

**Warning signs:** someone very helpful who soon asks for more access; other accounts
pressing to give someone commit rights ("the maintainer is too slow"); changes to the build,
release or check scripts, or binary or test files hard to read; a request to turn a check off
"just this once". In 2024 this pattern put a backdoor into xz, a compression library in most
Linux systems.

Access is lowered quietly when someone stops taking part or a warning sign appears. That is
normal practice, not an accusation.

## Security reports

They come through the repository's private vulnerability reporting or to
security@editbrain.org, never in a public issue. SECURITY.md says so and says which versions
are fixed. The maintainer fixes the bug, then publishes a notice.

## Not built

- The agents' GitHub account and its permissions.
- The scheduled agent runs: sorting reports, fixes, first reviews, drafts, release notes.
- Main's ruleset with pull requests, required checks and the code owner's approval, and the CODEOWNERS file.
- Every rule an agent needs written in the repository, so that a run with no memory of its own keeps them.
- The daily summary email, and the drafts the maintainer sends with one click.
- The pace written in the README, CONTRIBUTING.md and on the site.
- Issue and pull request templates that ask for what sorting and review need.
- Private vulnerability reporting turned on (it waits for the repository to be public).

## Open questions

- Which kinds of reply, if any, the agent may send itself after the first weeks.
