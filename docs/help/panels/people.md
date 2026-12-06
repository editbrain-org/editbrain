# The Characters panel

Who is in the project's takes, found from their faces on this machine, named once, and footage found by character, scene and kind of shot (the tool strip's **Characters**, or Window ▸ Tools ▸ Characters). It was the People panel.

## The characters

- Each character's picture is a close-up of them: the sharpest, best lit of their closer shots among their first takes, cut from that frame the first time the list shows them (in the background, a few seconds each; the small picture kept with the take shows until then).
- **Find faces in every take** reads the takes not read yet, in the background: two frames a second of each, every face found given a person. The line over it says how far it has got and about how long is left. On DNxHD 2048×1152 footage read from a NAS it takes about an eighth as long as the footage runs: 86 seconds of a take in about 10 seconds, the whole project's five hours or so in about 45 minutes. You can keep editing meanwhile.
- Takes can be read one by one too: choose files on the Project media tab and right-click ▸ **Find faces…**. Each file is also read as its ingest is done, unless Settings ▸ Media and ingest ▸ **Find faces when ingesting** is off.
- Each character has a face from the takes, **Person 1**, **Person 2**… to start: type their name and it is theirs everywhere. Under it, the **actor** who plays them, and how many takes they are in.
- **Their voice** is any transcript's speaker with the same name. Right-click ▸ **Name their voice in N takes** names it for you where an unnamed speaker (Speaker 2) talks mostly while the character alone is in the shot.
- With a script brought in (the [Page](help:panel/pages) panel), its characters' names are offered as you type a name, and in right-click ▸ **Name from the script**.
- Someone found as two people (as the light or the angle changed): right-click one ▸ **Same person as** ▸ the other. People whose faces come out alike enough are made one as takes are read.
- **Who is a character.** Someone seen now and then (a bit player, an extra, crew caught in a shot) is an occasional face, not a character. The project's rule decides: a character is seen at least 5% as often as the most seen person, and in at least 5 takes (the takes are counted once 10 have been read for faces; before that, how often decides alone). Hover the line at the top of the list to read what the rule comes to now; ⋯ ▸ **Who is a character…** opens it in Settings ▸ Project, where both numbers are set for everyone working in the project. An occasional face is left out of the list, of how many are in a shot, of on and off camera and of every search; none is deleted.
- **Whatever the rule says:** someone you name is a character. ⋯ ▸ **Show occasional faces and those marked not a character** lists the rest, dimmed; right-click one ▸ **Not a character** (ticked) to make them a character.
- Someone the rule keeps who isn't in the story: right-click ▸ **Not a character**, or choose them and press **Delete**. They leave the list and every search; the same command takes it back.
- To keep the list to the main cast: choose them (Ctrl+click or Shift+click for several), then right-click ▸ **Keep only the chosen as characters**; everyone else is marked not a character, after asking. **Mark the chosen not characters** does the same for just those chosen. Quicker still on a big project: **Mark those in fewer than so many takes not characters…** (the same menu) asks for a number and says, as you change it, how many it would mark and how many it would keep; the main cast are in many takes, crew and extras in a few.
- Faces seen fewer than three times (someone in the crowd, a poster) aren't listed; the line at the top counts them.

## Finding footage

Choose who in the list (Ctrl+click for several, or no one), set **Find footage** below it, and press **Find**. Nothing is read from the footage: every answer comes from the faces and the transcripts' speakers already found.

- **Scene**: a scene's number as the takes are slated (`36`, or `36, 37`). Empty looks through the whole project. It narrows every search.
- **Shot**: any of **ECU** (extreme close-up), **CU** (close-up), **MCU** (medium close-up), **Med** (medium), **Wide** and **2-shot**, by how much of the frame the face fills and how many are in the shot. A size and 2-shot together is a two-shot of that size; with a character chosen, a two-shot is that character and one other. Under them: **3-shot**, **Group** and **No one** (inserts, hands, an empty room). Over the shoulder is a close-up: the one with their back to camera has no face.
- **Seen**, **Speaking** (in the shot and their voice talking) or **Off camera** (their voice talking while they aren't seen).
- **Together** or **Any of them**, with several characters chosen.
- **Reframes**: only takes whose shot changes size, or who is in it, part way. It can't say why; where two or more faces move together it was likely the camera, and the results say so.

## In the sequence

Open **In the sequence** for the record monitor's sequence: who is on screen at the playhead and in what shot (it follows the playhead while stopped), and **Work out screen time**: how long each character is on screen and how long each speaks in the cut.

In a bin, the **Characters** and **Shots** columns (right-click the column titles) say who is in each take and its kinds of shot. The [Performances panel](help:panel/performances) has the shot and character filters too.

What is found opens as [a panel of its own](help:panel/found) that lasts while it is open.

The same search is the command `characters.search`, so a script or the Assistant can run it ("every close-up of Jane in scene 36").

What is found from faces is kept in the library beside the transcripts, so a take is read once whichever project uses it; the names are kept with the project, and characters are each project's own. Nothing leaves the machine. The tools are set up once with `scripts/faces_setup.sh` (about 250 MB).

Faces tell [Performances](help:panel/performances) which readings are on camera.
