# What editbrain holds to

This page is for anyone thinking of helping. It says what the project believes, why, and what follows when a change is proposed. The rules a change must keep are in [CONTRIBUTING.md](../CONTRIBUTING.md); this is the thinking behind them.

## The engine comes first

editbrain is an engine with an interface on top. Everything the program can do is a command or a query on the engine, and the interface uses the same commands as any script ([api-start.md](api-start.md)).

- A feature is built in the engine first and is complete there. The interface shows, asks and sends; it adds no ability of its own.
- A design names its commands before its windows.
- If a script cannot do it, it is not finished.

The reason: an editor's work should not be locked inside one window's buttons. A script, an assistant, a converter or another interface gets the whole program, not a part someone chose to expose.

## The interface is one flavor

The interface that ships is one way to use the engine, not the only one. Panels are single files on a panel API ([panels.md](panels.md)). Layouts, toolbars, keys, colors and icons belong to the person using them. Someone who wants a different interface altogether can build it on the same commands, and is welcome to ([second-shells.md](second-shells.md)).

## More than one way into a cut

A cut can be seen and shaped as a timeline, from the script and its takes, from the transcript, or as cards on a canvas. They are views of one cut: what is done in one is done in all.

Dialogue is a backbone of the program and only one part. A scene with no words is cut on the timeline, by eye, as it always has been. No view is the right one, and a new view is a good contribution.

## No assumptions about how editors work

The program does not decide what an editor usually does and build to that. Every action is in a menu, every setting is in Settings, every key can be changed.

Where a tool editors already know is the standard, editbrain follows it: trimming is Avid's trim mode, because that is what trimming means to the people who trim. editbrain is not a copy of another editor, and it does not reinvent what already works.

## What you shot stays yours

- Media enters by ingest and lives in the project's libraries. Nothing a project needs is kept anywhere else.
- Speech, faces and voices are worked out on the machine.
- Anything that would send footage, sound or words off the machine is asked about first, each time, unless the person says otherwise.
- No account, no telemetry, no dongle. A bug note is sent only when the person chooses to send it, after reading it ([bug-notes.md](bug-notes.md)).

## AI is a choice, and the production's to make

Each project says which AI it allows: none, models on this machine only, or those and outside services ([ai-policy.md](ai-policy.md)). The engine holds everyone to it, scripts and assistants included, and it can be locked.

With nothing connected and no internet, everything else works. An assistant gets the same commands as a script and no more. Transcribing and finding faces are tools, not generation, and every level has them.

## Fast, and proved

An editor feels a slow program before they can name it. Speed is measured by checks, with limits, on each system ([testing.md](testing.md)). A check that fails now and then is a bug to find, never a run to repeat. An odd measurement is chased to its cause, not written down as a known oddity.

## Fix the cause

A workaround is not shipped in place of a fix. What is not fixed is listed as open, in plain words, where everyone can see it ([future.md](future.md)).

## Documents say what is

A document states what the program does and why, in the present tense. How to use a feature is in the help; how it is designed is in its design page. Open work is in one list. A change that alters what a document says changes the document in the same commit.

## Open, and staying open

editbrain is under the GPL, version 3 or later: anyone may use, study, change and share it, and changed versions stay open. Three added terms keep it honest: the notice of where it came from is kept, a changed version says it is changed, and a changed version carries its own name. Contributions need only a sign-off; there is no agreement that hands anyone's work to a company.

## What would be most welcome

- Hardware: video cards, control surfaces, displays.
- Formats: more cameras, more interchange with other editors.
- Views and panels on the engine.
- Anything in Open now in [future.md](future.md).
