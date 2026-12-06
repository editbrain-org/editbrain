# Sequence differences and merges

Comparing two versions of a cut and merging them, the way a programmer reads a diff and
merges a branch, but judged by watching and listening. How to use it is in the help
([The Compare panel](help/panels/compare.md)); the commands are in [engine.md](engine.md)
(`CompareSequences`, `TakeChanges`). This page says what it is for and how it works.

## What it is for

1. **Review a recut.** What changed between v3 and v4 of Reel 2, each change played as before and after.
2. **Take one change across.** The director liked the new opening in v4 but not the rest: bring just that into v3.
3. **Merge two editors' work.** An assistant cut the music in a copy while the editor recut scenes; both land in one version, and where they touched the same place the editor watches both and picks.
4. **Follow a scene between reels.** A scene moved from Reel 2 to Reel 3 shows as a move, not as a delete and an add.

What it never does:

- Change a version silently. Every merge makes a new version in the bin; the ones compared stay as they were.
- Nest anything. Merged material comes in as ordinary pieces.
- Merge bins. Bins are locked and owned; only sequences are compared and merged.
- Touch media. Only the edit decisions move.

## What it stands on

| Foundation | What it gives |
| --- | --- |
| Each version is its own sequence in the bin (Reel 2 v3, v4); Duplicate makes the next | Every version is in plain sight. No hidden save points |
| A sequence knows its family and its parent, and the point in history it was made at | The common ancestor for a three-way merge |
| Every item keeps its origin through copies, moves, splits and new versions | Matching by identity, not by position: a trimmed shot is the same shot |
| Ids are tagged by who wrote them | Two machines never make the same id, so edits made apart can meet |
| The project file is a journal, each edit one entry with its undo | A sequence can be rebuilt as it was at any point |

## How the engine finds differences

One command, `CompareSequences`, answers the change list, so the shell, scripts and the
Assistant all get the same one. Reviewing an AI's edits is the same problem as reviewing an
assistant editor's.

**What it compares.** Two sides, each one sequence or a set of reels, and, for a three-way
merge, the base both came from. Comparing sets of reels is what lets a scene moved between
reels show as a move.

**Matching.** Pieces with the same origin are the same material, however trimmed or moved.
Material with no shared origin (a scene recut from scratch from the same clips, or two cuts
brought in from another system) is matched by clip and overlapping source range, and marked
as only likely the same.

**The kinds of change:**

| Kind | Means | Example |
| --- | --- | --- |
| Added / removed | Material on one side only | A cutaway added in v4 |
| Trimmed | Same material, a different head or tail | The close-up two frames shorter |
| Slipped | Same place and length, a different part of the source | A reaction from later in the take |
| Moved | Same material, elsewhere: another place, track or reel | Scene 12 now in Reel 3 |
| Replaced | Same place, different material | Take 3 in place of take 5 |
| Sound | Level, pan, a sound dissolve | Music down 3 dB under the speech |
| Transition | Added, removed, longer, shorter | A 1 s dissolve now 2 s |
| Finishing | Effects, color or titles changed: named, not detailed | "Color changed" |
| Tracks | A track added, removed or renumbered | A2 added for effects |

**Blocks.** Changes that belong together are grouped, so the list reads like the story, not
like the timeline: a run of shots that moved together is one move; trims inside one scene
are one block. A block takes its name from the sequence markers in it, else from its first
clip and timecode.

## Merging

A merge always makes a new version in the bin, built from one side plus the changes taken
from the other.

- **Two-way.** "Take from v4 into v3": the result starts as v3, and each change taken from
  v4 is applied to it. Taking all of them makes v4 again; taking none leaves v3.
- **Three-way.** Each side's changes are found against the base both started from. Where
  both changed the same material or the same stretch of time, it is marked as changed by
  both, and decided by watching.
- **How a take is made.** With the editing the engine already has: a shot added is spliced
  in, a shot taken out is extracted, a trim is a ripple trim of that edge, a move is an
  extract then a splice; sound, transitions and finishing are properties copied over.
- **Across reels.** A scene moved from Reel 2 into Reel 3 is one change on the set.
- **No editing on the Compare page.** A reviewer takes or leaves, and can put a follow-up
  mark on work still to do; it becomes an ordinary sequence marker on the result.

![The Compare panel](images/compare-panel.png)

Sharing a history of versions between machines (handoffs, a hub, review of a cut) is not
built: see [future.md](future.md), A git-like history for cuts.
