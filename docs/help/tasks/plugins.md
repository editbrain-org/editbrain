# Audio plugins

Besides its own effects, editbrain uses audio plugins installed on the machine: CLAP, LV2 and VST3 on Linux, CLAP and VST3 on Windows. On a Mac, audio plugins aren't hosted yet. A plugin is an insert like any other: on a sound clip, a sound track, a bus or the master, with its settings, its keyframes and its latency made up.

## Finding plugins

editbrain looks through the standard plugin folders (~/.clap and /usr/lib/clap, ~/.lv2 and /usr/lib/lv2, ~/.vst3 and /usr/lib/vst3, and CLAP_PATH, LV2_PATH and VST3_PATH when set) when it starts, for plugins new or changed since it last looked. On Windows the standard folders are each format's under Common Files (`C:\Program Files\Common Files\CLAP` and `\VST3`) and under `%LOCALAPPDATA%\Programs\Common`. **Settings ▸ Plugins** says what it found, adds folders of your own (a shared drive, say), and has **Scan for plugins** (new and changed ones) and **Scan every plugin again**.

Each plugin is tried in a process of its own, so one that crashes while it is looked at can't take editbrain down: it is listed under **Plugins that failed**, with why, and left out of Add insert until it scans cleanly (**Try them again** after updating it). A plugin has to be built for the system editbrain runs on: one built for Windows isn't loaded on Linux.

## Adding one

**+ Add insert** (the Inspector, for a sound clip) and **+ Insert** (a Mixer strip) open one list of everything a chain can take: chain presets first, then editbrain's own effects, then plugins. Type to search by name, maker or kind; **Built in**, **CLAP**, **LV2** and **VST3** narrow it to one, and **Every kind** to one kind (EQ and filters, dynamics, reverb…). The same plugin in two formats shows twice, its format beside it. Press Enter or click to add the one chosen. A plugin that failed its scan is shown dimmed, with why, and can't be added.

A plugin's insert shows its maker and format. **Window** opens the plugin's own window (its editor), floating over editbrain, as its makers drew it; **Close window** (or closing it) puts it away. Whatever you change in it is kept with the insert, one undo step a drag, named for what changed; a preset chosen in it is kept too. **Edit** opens its settings instead as rows, as the plugin names them; a setting can be keyframed like any insert's. A stereo plugin on a clip's sound (one channel) is fed it on both sides and gives back the two averaged; a mono plugin on a stereo track runs once a side.

## When a plugin stops or is missing

A plugin runs in a process of its own. If it crashes or stops answering, only it stops: its insert lets the sound through as it was (in step with the rest), the status bar says so, and the insert shows a banner: **Reload** starts it again from its settings, **Remove it** takes it off. A render with a stopped plugin finishes without it.

A project from another machine opens with every insert in place. A plugin this machine hasn't got is said to be missing: the sound plays without it, and its settings and everything it kept are left in the project untouched, so saving loses nothing and it comes back when it is installed (**Scan again**). **Replace…** puts another effect in its place.

## Not yet

Sidechain inputs, instrument plugins and plugin preset lists are not offered yet; an LV2 plugin's window is offered when it has an X11 one (most do; one drawn only with GTK or Qt isn't), else its settings are in Edit; plugins take mono and stereo (5.1 buses refuse them, saying why).
