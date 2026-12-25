"""Set a shot up in DaVinci Resolve: run as a program of its own by Send to Resolve.

    python resolve_send.py <the shot's folder> <its composition>

Resolve must be running with a project open, and its scripting open to other programs
(Preferences ▸ System ▸ General ▸ External scripting using: Local). In the project open
there: the plate's frames are brought into a bin named editbrain shots, a timeline named
for the version is made of them at the plate's size, the composition is put on its
clip (Resolve makes its Loader and Saver the Fusion page's MediaIn and MediaOut), and a
render job is added that writes OpenEXR frames into the shot's result folder. Resolve
writes only inside its own media storage: with the shot's folder outside it no job is
added (asked for one, Resolve stops on a message), and what is printed says so.

Prints one line of JSON: {"timeline", "project", "frames", "render": job id or None,
"result": the folder, "note": what to know} or {"error"}. Its own program, so that
Resolve's library is never loaded into editbrain.
"""
import json
import os
import sys
from editbrain import text as TX

FIRST = 1001
BIN = "editbrain shots"  # not text


def resolve_app():
    """Resolve's scripting object, or None with why."""
    if sys.platform.startswith("darwin"):
        api = "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting"  # not text
        lib = "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so"  # not text
    elif sys.platform.startswith("win"):
        api = os.path.join(os.environ.get("PROGRAMDATA", "C:/ProgramData"), "Blackmagic Design/DaVinci Resolve/Support/Developer/Scripting")
        lib = "C:/Program Files/Blackmagic Design/DaVinci Resolve/fusionscript.dll"  # not text
    else:
        api = "/opt/resolve/Developer/Scripting"
        lib = "/opt/resolve/libs/Fusion/fusionscript.so"
    api = os.environ.setdefault("RESOLVE_SCRIPT_API", api)
    os.environ.setdefault("RESOLVE_SCRIPT_LIB", lib)
    if not os.path.isdir(os.path.join(api, "Modules")):
        return None, TX.tr("DaVinci Resolve Studio was not found on this machine")
    sys.path.append(os.path.join(api, "Modules"))
    try:
        import DaVinciResolveScript as dvr
    except Exception as ex:  # noqa: BLE001  (its library not loading is said, not raised)
        return None, TX.tr("Resolve's scripting could not be loaded ({problem})", problem=ex)
    app = dvr.scriptapp("Resolve")  # not text
    if app is None:
        return None, TX.tr("Resolve is not running, or its scripting is closed to other programs (Preferences ▸ System ▸ General ▸ External scripting using: Local)")
    return app, ""


def inside(path, roots):
    path = os.path.realpath(path)
    return any(os.path.commonpath([path, os.path.realpath(r)]) == os.path.realpath(r) for r in roots if r)


def set_up(folder, comp):
    side = json.load(open(os.path.join(folder, "shot.json"), encoding="utf-8"))
    if side.get("plate_format") != "exr":
        return {"error": TX.tr("the shot's plate is a movie: it goes to Resolve as an OpenEXR sequence")}
    frames, (w, h) = int(side["frames"]), side["size"]
    result = os.path.dirname(side["result"])
    name = os.path.basename(result)
    app, why = resolve_app()
    if app is None:
        return {"error": why}
    project = app.GetProjectManager().GetCurrentProject()
    if project is None or app.GetCurrentPage() is None:
        return {"error": TX.tr("no project is open in Resolve: open the project the shot is to be worked on in, then send it again")}
    pool = project.GetMediaPool()
    root = pool.GetRootFolder()
    was = pool.GetCurrentFolder()
    shots = next((f for f in root.GetSubFolderList() if f.GetName() == BIN), None) or pool.AddSubFolder(root, BIN)
    pool.SetCurrentFolder(shots)
    try:
        got = pool.ImportMedia([{"FilePath": side["plate"], "StartIndex": FIRST, "EndIndex": FIRST + frames - 1}])
        if not got:
            return {"error": TX.tr("Resolve did not take the plate's frames ({plate})", plate=side['plate'])}
        clip = got[0]
        # A name no timeline has: asked for one that exists, Resolve stops on a message.
        taken = {project.GetTimelineByIndex(k + 1).GetName() for k in range(int(project.GetTimelineCount() or 0))}
        free = next(x for x in [name] + [f"{name}_{n}" for n in range(2, 1000)] if x not in taken)
        timeline = pool.CreateTimelineFromClips(free, [{"mediaPoolItem": clip}])
        if timeline is None:
            return {"error": TX.tr("Resolve made no timeline of the plate")}
    finally:
        if was is not None:
            pool.SetCurrentFolder(was)
    project.SetCurrentTimeline(timeline)
    notes = []
    timeline.SetSetting("useCustomSettings", "1")
    if not (timeline.SetSetting("timelineResolutionWidth", str(w)) and timeline.SetSetting("timelineResolutionHeight", str(h))):
        notes.append(TX.tr("the timeline could not be made {width}×{height}, the plate's size: set it in the timeline's settings before rendering", width=w, height=h))
    item = (timeline.GetItemListInTrack("video", 1) or [None])[0]
    if item is None:
        return {"error": TX.tr("the timeline Resolve made has no clip")}
    if item.GetDuration() != frames:
        notes.append(TX.tr("the timeline is {got} frames and the plate {frames}: this Resolve project's frame rate is not the shot's ({rate}), and a result of another length is not taken",
                           got=item.GetDuration(), frames=frames, rate=f"{side['rate'][0]}/{side['rate'][1]}"))
    if comp and os.path.isfile(comp):
        if not item.ImportFusionComp(comp):
            notes.append(TX.tr("the composition was not taken: bring it in on the clip in the Fusion page (Fusion ▸ Import Fusion Composition)"))
    out = {"project": project.GetName(), "timeline": timeline.GetName(), "frames": item.GetDuration(), "render": None, "result": result}
    # A render job only where Resolve can write: asked for one elsewhere it stops on a message.
    volumes = app.GetMediaStorage().GetMountedVolumeList() or []
    if inside(result, volumes):
        os.makedirs(result, exist_ok=True)
        ok = project.SetCurrentRenderFormatAndCodec("exr", "RGBHalfZIP1") and project.SetRenderSettings(
            {"SelectAllFrames": True, "TargetDir": result, "CustomName": name, "FormatWidth": int(w), "FormatHeight": int(h), "ExportVideo": True, "ExportAudio": False})
        job = project.AddRenderJob() if ok else None
        if job:
            out["render"] = job
        else:
            notes.append(TX.tr("no render job could be added: render OpenEXR frames from Deliver into {folder}", folder=result))
    else:
        notes.append(TX.tr("Resolve writes only inside its media storage, and the shot's folder is outside it: no render job is added. Render OpenEXR frames from Deliver into a folder in its media storage and move them to {folder}, "
                           "or add the folder shots go in to Resolve's media storage (Preferences ▸ System ▸ Media Storage) and send again", folder=result))
    app.OpenPage("fusion")
    out["note"] = "; ".join(notes)
    return out


def main():
    TX.set_language(os.environ.get("EDITBRAIN_LANGUAGE"))  # the shell's, which started this (docs/text.md)
    if len(sys.argv) < 2:
        print(json.dumps({"error": "resolve_send.py <the shot's folder> [<its composition>]"}))
        return 2
    try:
        out = set_up(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "")
    except Exception as ex:  # noqa: BLE001  (said as the answer)
        out = {"error": f"{type(ex).__name__}: {ex}"}
    print(json.dumps(out))
    return 1 if "error" in out else 0


if __name__ == "__main__":
    sys.exit(main())
