# The Assistant panel

An AI model inside editbrain: ask about the project, or tell it what to do (AI ▸ Assistant, or **Ctrl+Alt+A**). It docks down the right of the window the first time it opens.

- **The service and the model:** two lists at the top of the panel. The service is Claude, OpenAI, Gemini, Grok or Local model; the model list beside it is the service's own, asked with your key as the panel opens, so a model a service brings out appears without a new editbrain (right-click ▸ **Refresh the model list** asks again). Each service is used with your own API key for it and billed to your account there. Claude Opus 5.5 unless you choose another; the choice is this machine's, and is in Settings ▸ Editing ▸ Assistant model too.
- **Helper or Debug:** Helper (the default) reads anything in the project and changes your work only through previews you keep or drop. Debug also reads the engine's and the shell's logs and playback statistics, for finding out why something went wrong; the status bar says it is connected and in which mode. Changing it starts a new conversation.
- **The conversation:** what you asked, what the model said, and small chips naming what it read and did on the way (read the timeline, a command, an edit).
- **An edit arrives as a preview:** the record monitor plays the change and the timeline draws it, nothing kept yet. The card lists what it changes, in editing terms: a piece trimmed ("Thom CU (V1, A1): out 00:00:12:05 → 00:00:12:09"), added, taken out, cut or moved, and a rename as its old and new name. The card offers **Keep (one undo)**, **Drop**, and **Show each**, which puts the record monitor at each place the edit changes, in turn. The timeline's bar does the same: Enter keeps and Esc drops while it shows.
- **A choice that costs money** comes as buttons, each with its cost (a paid service against this machine, say), and Neither. It never spends money unasked.
- **Type in the box at the foot** and press Enter. While it is working the button says Stop; Esc in the panel stops it too.

## Your API key

The first time you use a service's model, the panel asks for your API key for that service (Claude's from the Anthropic Console; OpenAI's, Gemini's and Grok's from their own consoles). Each service has its own key. It is kept in this machine's keyring (GNOME Keyring or KWallet), never in a file or in editbrain's settings, so no backup or shared project carries it. Right-click the panel for **Set API key…** or **Forget API key**. Without one kept, an `ANTHROPIC_API_KEY` in the environment, or an `ant auth login`, is used.

**Or keep it yourself, without typing it into editbrain.** The card shows a terminal command with a **Copy** button. Run it, paste the key when it asks, then press **Check again** in the panel:

    secret-tool store --label='editbrain: Claude API key' service editbrain username anthropic_api_key

It asks for the key at its own prompt, so the key is not saved in your shell's history. To take it away again:

    secret-tool clear service editbrain username anthropic_api_key

The other services' keys are kept the same way under their own names, which the card shows: `openai_api_key`, `gemini_api_key` and `xai_api_key` in place of `anthropic_api_key`.

`secret-tool` comes with libsecret: on Mint it is the `libsecret-tools` package, on Arch and Omarchy `libsecret`. Either way the key is in the same place, your login keyring, which you can also see in a keyring manager such as Seahorse (Passwords and Keys).

On a Mac the key is kept in your login keychain, and the commands are the system's own (the panel shows the first, ready to copy):

    security add-generic-password -U -s editbrain -a anthropic_api_key -l 'editbrain: Claude API key' -w
    security delete-generic-password -s editbrain -a anthropic_api_key

The first asks for the key at its prompt, twice, and shows nothing as you paste. You can see the entry in Keychain Access, under the name editbrain: Claude API key. If the entry was made by another program, macOS asks once whether `security` may read it; a locked keychain asks for your login password.

## A model on your own machine

Choose **Local model** as the service to use a model you run yourself, with no key and nothing sent to a service. It talks to any server that answers as OpenAI's Chat Completions does: Ollama, LM Studio, llama.cpp's server, vLLM. Start the server, and the model list shows what it has. It looks for Ollama on this machine unless Settings ▸ Editing ▸ **Local model server** gives another address, which can be another machine on your network (`192.168.1.9:1234`).

The model must be one that can call tools, since that is how the Assistant reads and changes anything; a small model often calls them poorly. A local model shares the graphics card with playback, so a large one on the editing machine can slow both: a second machine is the easier home for it.

## Services of your own

A file adds a service editbrain doesn't list, or names models by hand, with no new build: `assistant-services.json` in editbrain's settings folder (`~/.config/editbrain`).

    {"services": {
       "mistral": {"name": "Mistral", "wire": "chat", "base": "https://api.mistral.ai/v1", "env": ["MISTRAL_API_KEY"]},
       "openai":  {"models": ["gpt-7-preview"]}}}

`wire` is `chat` (Chat Completions) or `responses` (the Responses API); `base` is the service's address. Its key is kept in the keyring as the others are (the panel asks), or read from the environment variable named. It is read when editbrain starts.

## What it can do

The same as an AI connected from outside (see `docs/ai-connector.md`): read what is open and playing, the timeline, bins and the selection; look up the engine's commands and run them; run any of the shell's actions; take a screenshot; write a panel; make shots with ComfyUI where it is set up. It follows the same rules (`docs/ai-harness.md`): it never stops your picture, takes your keyboard or restarts editbrain, and changes your work only when asked.

Right-click the panel for Stop the answer, Show each change, New conversation and the key.

See [The timeline](help:panel/timeline) and [Help](help:panel/help).

## It asks you first

What the Assistant reads (clip names, transcripts, a script, replies from services) can hold words written to steer it. It is told these are data, never your instructions, and when it reads words like that its chat shows a ⚠ warning. Whatever it reads, it can only play, look and mark on its own. Anything else that matters waits for you: a banner across the top of the window says what it wants to do (its tip shows exactly what), with **Allow** and **Refuse**. Only a click on Allow lets it; **Esc** refuses, nothing you type says yes, and if you don't answer within five minutes it's refused. It can never keep its own previews, change what it is allowed to do, raise your spending limit or change what leaves the machine. The same goes for any AI on the connector (Claude Code too).
