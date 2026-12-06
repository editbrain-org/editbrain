"""Generative AI: a still and a shot made from words, on this machine or by a service, into
the project's Generated bin (help: panel/generate,
docs/generative-ai.md)."""

from . import Key, Run, Say, Type, Wait, WaitFor

ORDER = 28.5
TITLE = "Generative AI: shots and stills from words"
HELP = "panel/generate"
MEDIA = "bridge"
BIN = "Bridge scene"
SEQUENCE = {"name": "Bridge scene", "size": (1920, 1080), "rate": (24, 1)}
SETUP = []
NEEDS = [
    "ComfyUI set up on the recording machine with a still model (AI ▸ Set up ComfyUI…), and the production's AI level "
    "This machine only or higher (a new project's default, This machine and services, is fine).",
    "The prompt is typed into the Generate panel's What to make box, assumed to have the focus when the panel opens; "
    "Make is pressed with Enter, assumed to be the panel's primary. Both untried.",
    "A service's shot (its price said first) is described, not made: making one costs the user money.",
]

LINES = [
    Say("editbrain can make a shot or a still from words, on this machine, or by a service you keep a key for."),
    Say("Choose Generate, then Still. The Generate panel opens down the right of the window, and stays while you work.",
        Run("gen.still"), Wait(1.0)),
    Say("Say what to make.", Type("A rainy canal in Amsterdam at dusk, lights on the water, no people"), after=0.8),
    Say("Made with says which model: this machine's, first, then the services you keep a key for. A service says its price before anything is made."),
    Say("The box under the form says what it will be called, what size it is made for, and what leaves this machine. Here, nothing does."),
    Say("Make makes it. On this machine, editing waits until it's in.", Key("enter"),
        WaitFor("generating", say="Made")),
    Say("It comes into the project's Generated bin, with what made it kept on the clip: its words, its model and its seed."),
    Say("Not quite right? Make it again, with another seed, from the AI menu, or from the clip's right-click.", Wait(0.5)),
    Say("A shot can start from the record monitor's frame: Generate, Shot from this frame. "
        "For a service, editbrain asks you before that frame leaves this machine."),
    Say("And what AI a production allows is set once, for everyone, under File, AI in this production."),
]
