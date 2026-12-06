# Connecting generative AI

editbrain can send work to four generative AI services and bring what they make back into the project: new shots, changed shots, stills, voice, sound effects and music. Whichever service makes it, the result comes in the same way: it is ingested into the project's **Generated** bin like any other media, and each clip keeps what made it (the service, model, prompt, seed and cost) so it can be made again or made differently.

| Service | Good for | Where it runs | Paying |
| --- | --- | --- | --- |
| [ComfyUI](#1-comfyui) | Anything an open model can do: shots from words or a frame (Wan, LTX), stills (Flux), upscaling, music (Stable Audio) | Your own machine, Comfy Cloud, or a rented GPU (RunPod) | Free on your own machine; Comfy Cloud from $20 a month; a rented GPU by the hour |
| [fal.ai](#2-falai) | The leading paid shot makers with one key: Veo, Kling, Wan and more | fal's servers | By the second of video made; failed ones aren't charged |
| [ElevenLabs](#3-elevenlabs) | Voice (temp voice-over, fixing a line), sound effects, music | ElevenLabs' servers | A monthly plan with credits |
| [Runway Aleph 2](#4-runway-aleph-2) | Changing a shot you already have: the weather, the light, an object, the style | Runway's servers | Credits, by the second of video |

Prices change often: each section links to the service's own pricing page rather than quoting it.

> **Status.** The account steps below (getting each service ready) work today. The steps marked **in editbrain** describe the generators connection, which is built.

## In your sequence's size and frame rate

Whatever makes it, a shot comes in matching the sequence you're cutting (the record monitor's, else the project's first): the model is asked for that aspect at the most pixels it makes and the frame rate nearest it makes, then the file is conformed to the sequence exactly before it's ingested. Scaled to fill the frame (little is cropped, since the aspect was asked for); a frame rate within 5% retimed frame for frame with the sound kept in pitch, as film is for PAL (LTX makes 25 fps for a 23.976 sequence, say); a farther one converted by repeating or dropping frames. A still comes in at the sequence's size. Each clip says how it was made and delivered (its `gen.format` property, such as "1280x704 at 24 fps made, 1920x1080 at 23.976 fps delivered (retimed)"), and the model's own file is kept beside the delivered one. A sequence with no size yet (its first clip sets it) keeps the model's size. Ask for another size and that is made instead.

**Nothing is left outside the libraries.** The service's file and the delivered one are made in a working folder (under `~/.cache/editbrain/generating`), and once ingest has the library's own copy (in the project's format, so it moves with the project like any other media) that folder is deleted, and so are ComfyUI's own copies on this machine (its output and the frames sent to it). Only an ingest that fails keeps the folder, and says where. The recipe (service, workflow, prompt, seed, sizes and the whole workflow sent) is kept on the clip itself, in its `gen.recipe` property. A ComfyUI in the cloud or on a rented GPU keeps its own copies there, which editbrain can't remove.

## Keys: keep them on your machine

Every service except ComfyUI on your own machine works with an **API key**, a long secret that lets anything holding it spend your credits. editbrain keeps keys in the system keyring (the one your desktop unlocks when you log in), on each machine. A key is never put in a project, a settings export, a log or the engine's preferences, and is never shown to an AI assistant connected to editbrain.

- Paste a key into **Settings ▸ Generative AI** only, never into a chat with an AI.
- If a key may have leaked, delete it on the service's site (each has a keys page) and make a new one.
- Each service lets you set a spending limit on its site. Set one before you start.

---

## 1. ComfyUI

ComfyUI runs AI models as **workflows**: boxes (nodes) wired together, one holding the prompt, one the model, one saving the video. editbrain sends it a workflow with your prompt filled in, waits, and brings back the file it saves. The same connection works wherever ComfyUI runs, so start on your own machine and move to the cloud when a job needs a bigger card.

### The easy way: Set up ComfyUI

You needn't know anything about ComfyUI. editbrain sets it up, and an AI assistant connected to it can explain each step as it goes.

1. Choose **AI ▸ Set up ComfyUI…** (or ask the assistant to set it up).
2. editbrain looks at the machine: the graphics card (its generation as well as its memory), and the free disk. It picks the models that card runs, or, if it runs none, suggests Comfy Cloud or a rented GPU instead (below). A 24 GB card runs LTX-2.3, which makes picture and sound together, and Wan 2.2 5B; a card of 10 to 23 GB runs Wan 2.2 5B. LTX-2.3 also needs a recent PyTorch (2.8 or later) in ComfyUI: on a Titan RTX it runs out of memory with PyTorch 2.6 and makes 2 seconds in about 2½ minutes with a current one. Wan made 2 seconds there in under 2 minutes. Which models each card runs, and which have been tried, is in `python/editbrain_gen/workflows.py`.

   If ComfyUI is already installed (in `~/ComfyUI`, say), it uses that one: it adds the model files it needs and changes nothing else. One already running is used as it is and never stopped. If that install's PyTorch is too old for LTX-2.3, it says so and asks before updating it, since that changes your install (nodes you added may need updating too).

   A fresh install is ComfyUI's tested release in a Python environment of its own, with the PyTorch build for your NVIDIA driver: about 7 GB, a few minutes.
3. It says what it will do, for example: "This installs ComfyUI in ~/comfy and downloads 18 GB of models. About 20 minutes on this connection. Go ahead?" Press **Go ahead**. It asks only this once.
4. It installs ComfyUI in a Python of its own, then downloads the models, with a progress dial in the status bar. Carry on editing meanwhile.
5. It adds the workflows that come with editbrain, tested and ready: a shot from words, a shot from a frame, a still, and music (Stable Audio).
6. It makes a short test clip into the **Generated** bin, so you can see it working.

From then on editbrain starts ComfyUI when it's needed and stops it when editbrain quits: you never open a terminal for it.

**What it can't do for you:** if the NVIDIA driver isn't installed, that needs your system password. The setup says so and shows the one command to run, then carries on. It never signs you up for anything or spends money: accounts, payment and keys for the cloud options are yours, though the assistant can walk you through each page.

> **Status.** Set up ComfyUI works through an AI assistant connected to editbrain today (the `setup_look` and `setup_comfyui` tools, [ai-connector.md](ai-connector.md)): it looks, tells you what it would take, and sets up only once you say yes. Without an assistant, **AI ▸ Set up ComfyUI…** does the same, or use the steps below.

**Workflows that come with editbrain today:** a still from words (Stable Diffusion XL, 7 GB of models, about 30 s a still on a 24 GB card), a shot from words or a frame (Wan 2.2 5B, 18 GB, about 2 minutes for 2 s), and a shot with sound (LTX-2.3, 24 GB cards with PyTorch 2.8 or later). A still comes in as a still clip: one frame, cut in for as long as you like (Settings ▸ Editing ▸ Still length sets how long it is when first cut in).

The steps below do the same by hand, for those who want to choose for themselves, and for Comfy Cloud and rented GPUs.

### 1a. On your own machine

What you need: an NVIDIA card with its driver installed (`nvidia-smi` in a terminal shows it), Python 3.12, and room for the models (a video model is 10–30 GB).

1. Open a terminal and make a place for ComfyUI with its own Python:
   ```
   python3.12 -m venv ~/comfy-venv
   source ~/comfy-venv/bin/activate
   pip install comfy-cli
   ```
2. Install ComfyUI: `comfy install` (it asks a few questions; choose NVIDIA). It goes into `~/comfy` unless you give `--workspace`.
3. Start it: `comfy launch`. Leave the terminal open. When it says it's running, open **http://127.0.0.1:8188** in a browser: you see ComfyUI.
4. Get a first workflow: in ComfyUI open **Workflow ▸ Browse Templates**, choose **Video**, then a Wan 2.2 text-to-video template (the 5B one suits a 12–16 GB card). It offers to download the model files it needs: let it.
5. Try it in ComfyUI first: type a prompt in the prompt box, press **Run**, and wait for the video. This proves the models are in place.
6. Save it for editbrain: **Workflow ▸ Export (API)**. Save it as `wan-text-to-video.json`. (The ordinary Save makes a different file that won't work: it must be **Export (API)**.)
7. **In editbrain:** Settings ▸ Generative AI ▸ ComfyUI. Set **Address** to `http://127.0.0.1:8188` and press **Test**: it says "ComfyUI is running". Under **Workflows** press **Add**, choose `wan-text-to-video.json`, and name it ("Wan shot"). editbrain finds the prompt box and the save box itself, and asks if it can't tell which is which.
8. **In editbrain:** choose **AI ▸ Generate a shot…** (choosing the Wan model), type what you want, press **Make**. A job appears in the Generated bin with a progress dial, and becomes a clip when it's done.

Each time after: `source ~/comfy-venv/bin/activate && comfy launch`, then use editbrain as usual.

**From the other machine on your network** (a second workstation, say): start ComfyUI as `comfy launch -- --listen 0.0.0.0`, and put `http://<this machine's address>:8188` as the Address there. ComfyUI has no password, so only do this on your own network or the direct 10GbE link, never on a network others share.

### 1b. Comfy Cloud

Comfy's own service: ComfyUI on their cards, with the models already there. Its API needs a paid plan (**the free plan has no API**); see [comfy.org/pricing](https://comfy.org/pricing/).

1. Sign up at [comfy.org/cloud](https://comfy.org/cloud) and choose a paid plan (Standard or above).
2. Open the platform page, find **API Keys**, press **+ New**, name it "editbrain", and copy the key (it starts `comfyui-`).
3. Build or open the workflow in Comfy Cloud's editor (the same templates as above), run it once there, then **File ▸ Export Workflow (API)**.
4. **In editbrain:** Settings ▸ Generative AI ▸ ComfyUI ▸ **Where**: Comfy Cloud. Paste the key, press **Test** ("Comfy Cloud: signed in"), then add the workflow as in step 7 above.

How many jobs run at once depends on the plan (1 on Standard, 3 on Creator, 5 on Pro); editbrain queues the rest.

### 1c. A rented GPU (RunPod)

The ordinary ComfyUI, on a card you rent by the hour: for a big model your card can't hold. See [RunPod's ComfyUI guide](https://docs.runpod.io/tutorials/pods/comfyui).

1. Make an account at runpod.io and add credit.
2. **Deploy a Pod** using the **ComfyUI** template, on a card with enough memory (24 GB or more for video). Check the template exposes **HTTP port 8188**.
3. Wait for port 8188 to show **Ready** in the console (from a few minutes to half an hour the first time).
4. Its address is `https://<pod id>-8188.proxy.runpod.net` (**Connect ▸ HTTP Service [Port 8188]** shows it). Open it, load the models your workflow needs, run it once, and **Export (API)** as above.
5. **In editbrain:** Settings ▸ Generative AI ▸ ComfyUI ▸ Where: **Address**, and paste that address. Test, add the workflow.
6. **Stop the pod when you're done**: it is charged while it runs, whether or not it's working. (With your RunPod key in Settings ▸ Generative AI, editbrain can start and stop the pod for you, so none is left running.)

Anyone who knows a pod's address can use its ComfyUI. Don't share it, and stop the pod after each session.

**Paid models through ComfyUI.** ComfyUI's built-in "partner" nodes reach some paid services (Runway Aleph 2, ElevenLabs, Kling, Veo and others), paid with Comfy credits. A workflow using them works through editbrain like any other. That is a way to try one without a separate account.

---

## 2. fal.ai

One account and one key for many hosted models, each called by its name (like `fal-ai/kling-video/...`). Pricing per model is on its page at [fal.ai](https://fal.ai/models); account-wide at [fal.ai/pricing](https://fal.ai/pricing).

1. Sign up at [fal.ai](https://fal.ai) and add credit under **Billing** (and set a limit).
2. Open [fal.ai/dashboard/keys](https://fal.ai/dashboard/keys), press **Create Key**, name it "editbrain", choose the **API** scope (not Admin).
3. Copy the key **at once**: fal shows it only this one time.
4. **In editbrain:** Settings ▸ Generative AI ▸ fal.ai. Paste the key and press **Test**. The test makes one small, cheap still (Flux Schnell, a fraction of a cent) and shows it, so you know the key works.
5. **In editbrain:** under **Models**, the common shot makers are listed (Veo, Kling, Wan) with what each costs a second; tick the ones you want. Another model is added by its name from its fal page.
6. **In editbrain:** **AI ▸ Generate a shot…**, choose a Kling model (say), type the prompt, choose a length, **Make**. A frame chosen on a monitor can go with it as the first frame.

---

## 3. ElevenLabs

Voice from text (and changing one voice into another), sound effects up to 22 seconds, and music from 10 seconds to 5 minutes. Plans at [elevenlabs.io/pricing](https://elevenlabs.io/pricing).

**Music license, read this first:** music from ElevenLabs needs an extra license for film, TV, advertising and games ([its terms](https://elevenlabs.io/music-rights)). For a film, make music with Stable Audio through ComfyUI instead (its license lets you own and sell what it makes, unless your organization earns over $1M a year: [stability.ai/license](https://stability.ai/license)), or get that license.

1. Sign up at [elevenlabs.io](https://elevenlabs.io) and choose a plan (the free one has no commercial rights).
2. In the dashboard find the **API Keys** page (under Developers), create a key, name it "editbrain", copy it.
3. **In editbrain:** Settings ▸ Generative AI ▸ ElevenLabs. Paste the key, press **Test** (it shows your plan and the credits left).
4. **In editbrain:** the **Dialogue** panel's **Made by** offers ElevenLabs once the key is kept: an actor's line fixed, or a voice-over made, in a voice cloned there from its reference (deleted after each use), for a voice whose speaker agreed. About a credit a character.
5. **In editbrain:** **AI ▸ Voice…** (choose a voice, type the line), **AI ▸ Sound effect…** (describe it, choose a length) or **AI ▸ Music…** (describe it, choose a length, with or without singing). Each comes into the Generated bin as a sound clip.

---

## 4. Runway Aleph 2

Changes a shot you already have, as you describe it ("make it night", "take the sign off the wall"), keeping the rest. A shot of 2 to 30 seconds goes up, at 30 frames a second or fewer and under 16 MB, and comes back the same length. Prices on [Runway's developer site](https://dev.runwayml.com/).

1. Make a developer account at [dev.runwayml.com](https://dev.runwayml.com) (separate from a Runway app account) and buy credits.
2. Under **API Keys**, create a key named "editbrain" and copy it.
3. **In editbrain:** Settings ▸ Generative AI ▸ Runway. Paste the key, press **Test** (it shows the credits left).
4. **In editbrain:** mark in and out on a clip or the sequence (2 to 30 seconds), then **AI ▸ Change this shot (Aleph)…**, describe the change, **Make**. editbrain makes the piece small enough to send (a 1080p proxy, under 16 MB), and the result comes back as a new clip beside the original in the Generated bin, ready to cut in over it.

---

## With an AI assistant

An AI connected to editbrain ([docs/ai-connector.md](ai-connector.md)) can use the same services: "make me three versions of a rainy street establishing shot with Kling", say. It sees the services you've set up and their costs, never the keys, and asks before spending more than the limit set in **Settings ▸ Generative AI ▸ Ask before spending over**. What it makes lands in the Generated bin like anything else.

---

## How it is built

Making a shot or a still is the engine's: one command, `Generate`, whoever asks (the Generate panel, a script, an assistant). The engine takes from the project what the make needs (the sequence it is for, the shot's name, the frame or the piece of video it starts from, what the production's AI policy allows), has the render queue save the record monitor's frame or render the marked piece of the cut, and answers at once with a job; the job runs on a thread of its own. What comes back is conformed to the sequence's size and rate, ingested into the project's library and its Generated bin with what made it on the clip (its `gen.*` properties, the whole recipe among them), and cut in when asked, one undo step. The working folder (in the cache) goes once the library has its copy; it is kept, and said, only if the ingest fails.

The models, each vendor's requests and the ComfyUI conversation are `python/gen_worker.py`'s, a worker the engine runs (`python/editbrain_gen`: `services.py` for the vendors; `here.py`, `comfy.py`, `local.py`, `workflows.py` and `spec.py` for ComfyUI on this machine). It knows nothing of the project, the policy or the money: it says what the models are, what one would be asked and what the vendor says it costs, and makes one shot. A service's key is read from the keyring there and goes nowhere else: not to the engine, not into a log. What a service is sent is its request's fields and the frame or video the model takes, nothing more.

- **A shot's name** is its title as given (versioned up, `_v002`, if a clip has it or a version of it), else `<shot>_Gen_v001` after the shot it is made from (the clip a video is taken from, or the clip in the cut at the frame or the piece taken), else a shot id, `Gen_7F3A9C`. Never its prompt: that is in its recipe. A made clip's recipe (`GetGenerated`) gives its name without its version as the title, so the clip made again, with another seed or its prompt changed, is the next version of its own name.
- **The month's limit** is held in the engine alone (`generate.rs`): the price is asked of the service first, and a make that would pass the limit, or costs more than the price agreed to, is refused with nothing sent. What a make cost is added to the month's spending once the service has made it; a request the service could not be reached about for ten minutes is counted too, since it may have been made. Dialogue's voice services are held by the same limit.
- **Footage leaving the machine** is asked about by whoever asked for the make: with Ask before footage goes to a service on and no choice stated, `Generate` makes nothing and answers with what to ask.
- **A make on this machine** has the card to itself: the engine sets the `gen.making` preference from before ComfyUI starts until the shot is in its bin and ComfyUI has stopped, stops playback and keeps it stopped, and lets go of its decoded frames. The shell shows the bar and grays the monitors and the timeline while it is set. One whose making process is gone is taken away by the engine.
- **The jobs** are this session's, in the engine (`GetGenerateJobs`); status says the ones being made. A stopped make ends on this machine, and is canceled at a service if the service has not started it.
- **Made inside a tracked plane** (Tracking ▸ Make inside the plane…) is the same command: the engine cuts the shot's frames, draws the plane's mask from its track, sends both and cuts the result in above the shot.

Setting ComfyUI up (AI ▸ Set up ComfyUI…: installing it, fetching model files, a test shot), and keeping a service's key in the keyring are the shell's own helpers. Reading Higgsfield's model list again is the worker's, asked by the engine (`RefreshGenerateModels`).

**Keys stay out of the engine.** A service's key is kept, tested and forgotten by Settings ▸ Generative AI, which writes the system keyring itself; the generation worker reads the key from the keyring when it calls the service. The engine never holds a key, so none is in a project, a preference, a log or anything the engine sends: a script that wants a service's models keeps the key in the keyring first, with the system's own tools or the Settings window. What this machine's install can run is the worker's to say (`GetGenerators`' `local`: its PyTorch, the workflows that runs, those needing a newer one, the model files each still lacks, whether ComfyUI answers now): the Assistant's `generators` and `generate` tools ask the engine for it.

The checks stand in for the services and for ComfyUI (`python/gen_stand_ins.py`): the suite tells the engine's worker where they listen ([testing.md](testing.md)), so no key is read, nothing is spent and no card is needed.
