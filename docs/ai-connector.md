# The AI connector

An AI assistant can be connected to editbrain while it runs, to help edit and to debug it. The connector is a small program speaking the Model Context Protocol (MCP), which Claude Code, the Claude app and other AI tools plug into. It works through the same engine commands, shell actions and panel checker any script uses, so it can do nothing a script couldn't. Every AI it connects is first given [the harness rules](ai-harness.md): never stop someone's picture, take their keyboard or change their work unless asked.

## Connecting

With editbrain running, add it to Claude Code once:

```
claude mcp add editbrain -- ~/editbrain/scripts/editbrain-ai
```

or, for debugging too:

```
claude mcp add editbrain-debug -- ~/editbrain/scripts/editbrain-ai --debug --name debugger
```

From an installed release ([releases.md](releases.md)) the command is the AppImage's own file with `ai` first (`~/Applications/editbrain.AppImage ai`), `editbrain ai` where the Debian package is installed, and on Windows the installed Python running the connector (`runtime\python.exe -m editbrain_ai` in the installed folder, with `PYTHONPATH` set to its `python` and `python\editbrain_api` folders).

### Other AI tools

The connector is not Claude's alone: any tool that takes MCP servers started as a command (stdio) connects the same way, and is given the same rules and tools. The command is `scripts/editbrain-ai` (or the release's, above); the name is yours to choose.

OpenAI's Codex, in `~/.codex/config.toml`:

```
[mcp_servers.editbrain]
command = "/home/you/editbrain/scripts/editbrain-ai"
```

Google's Gemini CLI, in `~/.gemini/settings.json`:

```
{ "mcpServers": { "editbrain": { "command": "/home/you/editbrain/scripts/editbrain-ai" } } }
```

Any other tool (one running Grok among them): where it lists its MCP servers, add one of the stdio kind with that command and no arguments (`--debug --name debugger` for debugging). Give the whole path; these files do not expand `~`.

Any MCP client starts `scripts/editbrain-ai` the same way, talking over its standard input and output. It finds the running engine as every client does (`EDITBRAIN_SOCKET`, else the usual socket). While it is connected, editbrain's status bar says so: "AI: connector (helper)", in red when one is in debug mode. A connection whose program has gone is dropped from it within a few seconds.

## Its tools

| Tool | What it does |
| --- | --- |
| `harness` | The rules for an AI on a running editbrain (docs/ai-harness.md), and the primer (docs/ai-primer.md): how editbrain is put together, its words, the chores and how to show the user things. Read first. |
| `status` | What's open and playing: each monitor, the project and its sequences, the proxy mode, the connector's mode. |
| `timeline` | A sequence's tracks and items (the record monitor's by default). |
| `objects` | Project objects (bins, clips, sequences, folders) by kind or id, with their properties. |
| `api_reference` | The engine API reference: a message's section, or those mentioning a word. |
| `edit` | Changes to the project, as the user sees them first: engine commands made in a preview the record monitor plays and the timeline draws, with a bar asking to keep or drop it (below). It comes back as soon as the preview is open, so the AI can say what it changes and show it; another edit is refused until the user answers. |
| `preview_answer` | The user's answer to the last preview (kept or dropped, and why), waiting for it a while; still open, it says so. |
| `interface_keys` | The interface preferences an AI may change: keys, layouts, theme, text size and every setting outside Settings' Project area (never the interface size). |
| `change_interface` | Change those at once; the Assistant shows a card to keep the change or put it back. |
| `put_back_interface` | Put the last interface change back as it was. |
| `engine_command` | Any engine command, by name (`SetProperty` or `set_property`) with its fields as JSON, made at once. For the project, `edit` is the way. |
| `engine_query` | Any engine query, the same way. |
| `generators` | What media this machine can make: its card, its ComfyUI, and the workflows the card runs, with any model files missing ([generative-ai.md](generative-ai.md)). |
| `setup_look` | What setting up ComfyUI would take on this machine: an install found or a fresh one, the GB to download, the disk free, anything in the way. Changes nothing. |
| `setup_comfyui` | Sets ComfyUI up as `setup_look` said, in the background, once the user has said yes to that size: install or adopt, model files (downloads pick up where they stopped), a test shot. `generators` says how far it is. |
| `generate` | Make a shot with ComfyUI on this machine (started if it isn't running) into the project's Generated bin, its prompt and seed kept on the clip. Takes minutes. |
| `services` | Services elsewhere that make shots on the person's own paid account: which have a key kept, their models, this month's spending; with `model`, its price now. |
| `generate_elsewhere` | Make a shot on one of those services at the price the person agreed (`agreed_usd`), asked first. |
| `design_guide` | The design guide (docs/design-guide.md), to read before writing a panel. |
| `title_guide`, `title_presets`, `title_from_preset`, `title_check`, `title_look` | How a Titler title is made, its presets, a preset filled in, a title checked, and a contact sheet of it; they change nothing. |
| `make_title`, `change_title` | A new Titler title clip, or one changed, as a preview the person keeps or drops. |
| `actions` | The shell's actions (what keys, menus and buttons run), with what each does. |
| `run_action` | Run a shell action by name with its arguments, as its key or menu would; gives what it returned. |
| `selection` | What is chosen in each panel, as engine ids. |
| `screenshot` | A picture of editbrain's window as the screen shows it, monitors included. |
| `write_panel` | A panel of the AI's own: checked by the panel checker, then saved whole into the user's panels folder, where it loads at once; one that fails isn't saved. |
| `log` (debug) | The end of the engine's or the shell's log, optionally only lines with a word. |
| `playback_stats` (debug) | Frames shown, refreshes missed, the pacer's late ticks and the decode load. |

Helper mode is the default. Debug mode (`--debug`) adds the last two. Neither restarts or stops the engine: that is always the user's call.

## Keeping or dropping its changes

The AI makes every change to the project with `edit`, which opens a preview transaction (the engine's BeginTransaction with preview). While it is open, the record monitor plays the change and the timeline draws it, and a bar across the top of the timeline names it ("connector preview: “Stack the takes” (4 edits)") with **Keep** and **Drop**. Enter keeps and Esc drops while it shows; the other keys go on as ever, so it can be played first. Kept, it is one undo step under its name; dropped, it leaves nothing. Any command in it failing drops it all before it shows. An edit of the user's own while the bar is up keeps the preview first, as the engine always does. Unanswered after five minutes (the AI may ask for longer), it is dropped.

Settings ▸ Editing ▸ **Keep AI edits at once** (the preference `ai.keep_previews`) skips the asking: each change is kept as it is made, still one undo step.

The connector and the shell talk through two preferences: `ai.preview` (what is showing: its id, name, how many edits, and from which connection) and `ai.preview_answer.<id>` ("keep" or "drop"), both removed once answered. See `python/editbrain_shell/ai_preview.py`.

## How it reaches the shell

The shell's actions run inside the shell, so the connector asks for them through the engine: it sets a preference `shell.request.<id>`, the shell runs the action at once and answers in `shell.reply.<id>`, and the connector removes both. See `docs/panels.md` and `python/editbrain_shell/requests.py`. Its code is `python/editbrain_ai/` (the tools in `tools.py`, the MCP server in `__main__.py`); `python/ai_connector_check.py` drives it as a client does, in the suite.

## Still to come

Worked examples of the common chores, each run in the suite; and fitting the connector to the model connected, with several models at once.

## The Assistant panel

The same tools inside editbrain (AI ▸ Assistant, Ctrl+Alt+A): a conversation with Claude, or with a model of OpenAI's, Gemini's or Grok's (the machine's preference `assistant.model`, a model's id: `SetPreference` sets it, as the panel and Settings do), on your own API key for that service kept in the system keyring, its edits as previews kept or dropped from the panel's card, a choice that costs money offered as buttons. It runs the connector's MCP server in-process (`editbrain_ai/assistant.py`), so the panel and Claude Code always have the same tools. The services are listed in `editbrain_ai/services.py`. A service's models are its own list, asked of it with the user's key (`services.refresh`) and kept beside the cache for when it can't be asked; the few named in the code are what is shown before that. A model only the service lists is named with its service before it (`openai:model-id`). The Local model service is a server of the user's own that answers Chat Completions, with no key, at the machine's preference `assistant.local_address` (Ollama's on this machine when unset); with its address on this machine the AI policy counts it as local, not a service. The user's file `assistant-services.json` in the settings folder adds services and names models. Claude is spoken to through its SDK; the others over plain HTTPS (`editbrain_ai/wires.py`): OpenAI and Grok by the Responses API, with nothing kept by the service and each reply's items given back whole, Gemini by Chat Completions, a tool call's thought signature given back with it. Each reply is turned into the shapes Claude's come in, so one loop serves them all and a conversation can go on with another service's model. See `docs/help/panels/assistant.md`; `python/assistant_check.py` checks it with a scripted stand-in for Claude, `python/assistant_services_check.py` the other services with a stand-in server.
