# Security

## Reporting a problem

Report a security problem privately, never in a public issue:

- by email to **security@editbrain.org**, or
- on GitHub, with **Report a vulnerability** on the repository's Security tab.

Say what you found, which version or commit it is in, and how to make it happen. A report is answered within a week. The fix is made in private and released, and the report is published after that, with credit to you unless you ask for none.

## What counts

Anything that lets someone else's file, project, plugin, network message or bug-note reply do more than it should on an editor's machine, for example:

- a project, media file, LUT, title, interchange file (AAF, EDL, XML, ALE) or plugin list that runs code or writes outside where it should when opened;
- the engine's socket or the connector answering anyone but the user who started it;
- a key (the Assistant's, a generation service's) leaving the machine other than to the service it is for, or being written in clear to a file or log;
- a bug note sending more than the note shown before Send;
- the bug-note relay (`services/bug-relay/`) filing, reading or exposing what it shouldn't.

A crash or a wrong result on an ordinary file is a bug, not a security problem: report those as issues.

## Supported versions

Only the latest release is fixed. editbrain is at 0.x: there are no long-term branches.
