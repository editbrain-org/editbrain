"""AI in this production: the levels, the lock and the badge, and what a level doesn't
allow refused, saying why (docs/tutorials.md; help: task/ai-in-a-production)."""

import os

from . import Engine, Key, Run, Say, Wait

ORDER = 28
TITLE = "AI in this production"
HELP = "task/ai-in-a-production"
MEDIA = "scene16"  # The Cosmonaut, scene 16's dailies
BIN = "Scene 16"
SEQUENCE = None

HOME = os.environ.get("EDITBRAIN_TUTORIALS") or os.path.expanduser("~/editbrain-tutorials")
THIS = os.path.join(HOME, "projects", "ai_policy.ebp")  # the runner's project for this tutorial
PASSWORD = "scene sixteen"

# The production set to This machine only and locked, as the window's Apply does, then
# the open project opened again so the badge at the foot reads it (it reads the policy
# when the shell sets it, or a project opens).
SETUP = [
    Engine("set_ai_policy", {"level": "local", "lock": PASSWORD}, caption="This machine only · Lock it with a password · Apply"),
    Run("project.open", {"path": THIS}),
]
NEEDS = [
    "The level is chosen and locked before the recording, with the engine's SetAIPolicy, as the window's Apply does: "
    "the window's level buttons, its toggle and its password boxes need a step that clicks and types into a dialog. "
    "The recording shows the window as it is once locked, and says how it was done.",
    "The badge is read again by opening the open project again (project.open of its own path), as the shell reads it "
    "only when it sets the policy itself or a project opens.",
]

LINES = [
    Say("This is editbrain. In this tutorial you'll see which AI a production allows, and how it's locked."),
    Say("Each project says which AI it allows, chosen once for the whole production. Everyone who opens it, on any machine, "
        "works within it, and so do scripts, the Assistant and any AI tool connected to editbrain."),
    Say("The badge at the foot of the window says the level at all times, with a padlock when it is locked.", Wait(1.5)),
    Say("Choose File, AI in this production, or click the badge.", Run("project.ai_policy"), after=1.2),
    Say("No AI means nothing is made by a model: no generated shots, stills or voices, no dialogue synthesis, and no Assistant."),
    Say("This machine only allows models that run here: shots, voices and dialogue made on this machine. Nothing is sent to a service."),
    Say("This machine and services allows everything, with services using your own keys, and the Assistant too."),
    Say("Only making content counts as AI. Transcribing, finding speakers, lining up words and finding faces are tools, "
        "and every level has them."),
    Say("Tick Lock it with a password, type it twice, and Apply. Changing the level then needs that password."),
    Say("Locking gives a recovery code, shown once. Keep it apart from the password: either one unlocks it."),
    Say("To change a locked level, type the password or the code. Keep it locked changes the level, and keeps the lock."),
    Say("This production keeps AI to this machine, so the Assistant, which talks to a service, is refused, saying why.",
        Key("ctrl+alt+a"), Wait(2.0)),
    Say("What the level doesn't allow stays in the menus, grayed, with the reason. A new project asks which level it is."),
    Say("That's AI in this production."),
]
