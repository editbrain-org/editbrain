# AI in this production

Each project says which AI it allows, chosen once for the whole production. Everyone who opens it, on any machine, works within it, and so do scripts, the Assistant and any AI tool connected to editbrain.

| Level | Allows |
| --- | --- |
| **No AI** | Nothing made by a model: no generated shots, stills or voices, no dialogue synthesis, no Assistant, no connected AI tool |
| **This machine only** | Models that run here: shots made by ComfyUI on this machine, voices and dialogue made here, the Assistant with a model run on this machine (its Local model service). Nothing is sent to a service: no footage, voice or words leave |
| **This machine and services** | Everything above, and services with your keys (Higgsfield, fal.ai, ElevenLabs), the Assistant with a service's model (Claude, OpenAI, Gemini, Grok or one you add) and connected AI tools |

Only synthetic generation and outside models count. Transcribing, finding speakers, lining up words and finding faces are tools: every level has them.

## Choosing and locking

- **AI ▸ AI in this production…** (or a click on the badge at the foot of the window) chooses the level.
- **Lock it with a password**: changing it then needs that password. Locking gives a **recovery code**, shown once: keep it apart from the password. Either unlocks it (the code in any case, with or without its dashes). **Keep it locked** changes the level and keeps the lock.
- A new project asks which it is: This machine and services (all of it) is first, and what it gets if the question is left. A project from before is This machine and services too, unlocked, as editbrain worked until now.
- The **badge** at the foot of every window says it at all times: No AI, AI: this machine only, AI: this machine and services, with 🔒 when locked (hover: who locked it and when).

## How it holds

- The policy is kept in the project file as one of its settings, beside the history: no edit, undo, redo or going back to a version touches it, and changing it is not an undo step. Only the engine's `SetAIPolicy` changes it; the engine's Status says it (`ai_policy_json`, without the hashes). The password and recovery code are kept only as salted PBKDF2-SHA256 hashes.
- Everything that generates asks first. Dialogue is the engine's own to hold (`ai_policy::check`, in each of its commands: a line fixed, a voice-over, a sentence said again, a voice designed, a voice service's price and its takes), so a script is refused in the same words as the panel. So is generation (`Generate` and `QuoteGenerate`: shots made here or by a service, a shot service's price). The rest ask in Python (`editbrain.ai_policy`): the Assistant, and every tool of the connector. Commands are refused saying why, and grayed on the menus with the reason; Generate's Make, Dialogue's buttons and the Assistant's Send say it too, and a service the policy doesn't allow stays in Dialogue's Made by, grayed, "not in this production".
- Underneath, the engine refuses made media the policy doesn't allow coming into the project: clips marked as generated (`gen.where`), as synthetic speech (`synth.recipe`, by its engine) or a designed voice. What is already in the project stays.
- It holds editbrain and anything driving it. It is no protection against someone editing the project file by hand: a studio that needs that keeps its files where only it can write.
