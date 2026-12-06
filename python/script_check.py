"""Scripts read in for the Page by the engine (LoadScript told only to read:
crates/engine/src/script.rs), with the engine alone; Qt here only writes the PDFs.

    .venv/bin/python python/script_check.py --dir /tmp/script

The same two scenes written four ways, each read into scenes of lines:
- Fountain: a title page, a heading with #36#, a character with (V.O.), a parenthetical,
  dialogue on two lines made one, dual dialogue (^), a transition, a === page break, a
  note and the boneyard left out.
- Final Draft (.fdx): the same by paragraph type, the scene numbers and the page Final
  Draft gives the scene.
- A PDF laid out as a screenplay (Courier 12, the usual margins), two pages: scene
  numbers either side of the headings, the printed page number top right, a speech
  broken by the page with (MORE) and JANE (CONT'D), read back as one line on page 1;
  dialogue, parentheticals, characters and transitions told apart by where they sit;
  read the same by the Qt worker alone (python/pdf_words.py), as where poppler's
  pdftotext isn't installed.
- A page that is mostly talk, laid out as InDesign does (dialogue 1.4" in, names
  centered), its heading "16. HARBOR. EXT. DAY": the heading and its number found,
  and the margin taken from where the action starts, with the heading and without.
- The same PDF scanned (its pages as pictures, no text): read from the pictures by
  tesseract where it is installed; without reading the pictures, refused saying why.
- Pasted text laid out with spaces (as copied from a PDF), and pasted Fountain.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys

sys.path[:0] = [os.path.dirname(__file__), os.path.join(os.path.dirname(__file__), "editbrain_api")]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from editbrain.client import Engine  # noqa: E402


class Check:
    def __init__(self):
        self.failures = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}", flush=True)
        if not ok:
            self.failures.append(what)

FOUNTAIN = """Title: The Kitchen
Author: A. Writer

INT. KITCHEN - NIGHT #36#

Rain on the window. JANE (40s) stirs a pot that has long since boiled dry.

[[a note that is left out]]
/* and the boneyard
   left out too */

TOM (V.O.)
I'm on my way.

JANE
(not turning)
You said you'd be home
by nine.

TOM ^
Traffic.

CUT TO:

===

EXT. STREET - CONTINUOUS #37#

Tom runs through the rain.
"""

FDX = """<?xml version="1.0" encoding="UTF-8" standalone="no" ?>
<FinalDraft DocumentType="Script" Template="No" Version="5">
<Content>
<Paragraph Number="36" Type="Scene Heading"><SceneProperties Length="1" Page="41" Title=""/><Text>INT. KITCHEN - NIGHT</Text></Paragraph>
<Paragraph Type="Action"><Text>Rain on the window. JANE (40s) stirs a pot.</Text></Paragraph>
<Paragraph Type="Character"><Text>TOM (V.O.)</Text></Paragraph>
<Paragraph Type="Dialogue"><Text>I'm on my way.</Text></Paragraph>
<Paragraph Type="Character"><Text>JANE</Text></Paragraph>
<Paragraph Type="Parenthetical"><Text>(not turning)</Text></Paragraph>
<Paragraph Type="Dialogue"><Text>You said you'd be </Text><Text Style="Italic">home</Text><Text> by nine.</Text></Paragraph>
<Paragraph Type="Transition"><Text>CUT TO:</Text></Paragraph>
<Paragraph Number="37" Type="Scene Heading"><SceneProperties Page="42"/><Text>EXT. STREET - CONTINUOUS</Text></Paragraph>
<Paragraph Type="Action"><Text>Tom runs through the rain.</Text></Paragraph>
</Content>
<TitlePage><Content><Paragraph Type="Title"><Text>The Kitchen</Text></Paragraph></Content></TitlePage>
</FinalDraft>
"""

# A screenplay page at 72 points an inch: (inches from the left, text), None a blank line.
PAGE1 = [(1.0, "36"), (1.5, "INT. KITCHEN - NIGHT"), None, (1.5, "Rain on the window. JANE (40s) stirs a pot that has"), (1.5, "long since boiled dry."), None,
         (3.7, "TOM (V.O.)"), (2.5, "I'm on my way."), None, (3.7, "JANE"), (3.1, "(not turning)"), (2.5, "You said you'd be home by nine. You"),
         (2.5, "always say nine."), (3.7, "(MORE)")]
PAGE2 = [(3.7, "JANE (CONT'D)"), (2.5, "And it's always ten."), None, (6.0, "CUT TO:"), None, (1.0, "37"), (1.5, "EXT. STREET - CONTINUOUS"), None, (1.5, "Tom runs through the rain.")]


def write_pdf(path, pages, scanned=False):
    from PySide6 import QtCore, QtGui
    w = QtGui.QPdfWriter(path)
    w.setPageSize(QtGui.QPageSize(QtGui.QPageSize.PageSizeId.Letter))
    w.setPageMargins(QtCore.QMarginsF(0, 0, 0, 0))
    w.setResolution(72)
    p = QtGui.QPainter(w)
    for n, page in enumerate(pages):
        if n:
            w.newPage()
        if scanned:
            img = QtGui.QImage(612 * 2, 792 * 2, QtGui.QImage.Format.Format_RGB32)
            img.fill(QtGui.QColor("white"))
            q = QtGui.QPainter(img)
            q.scale(2, 2)
            draw_page(q, page, n)
            q.end()
            p.drawImage(QtCore.QRectF(0, 0, 612, 792), img)
        else:
            draw_page(p, page, n)
    p.end()


def draw_page(p, page, n):
    from PySide6 import QtGui
    # A typewriter face that is installed (Courier itself often isn't): drawn as one,
    # a missing face's stand-in places letters one by one, which pdftotext copes with
    # but tesseract reads badly.
    fams = set(QtGui.QFontDatabase.families())
    f = QtGui.QFont(next((n for n in ("Courier Prime", "Courier New", "Liberation Mono", "DejaVu Sans Mono") if n in fams), "Monospace"))
    f.setStyleHint(QtGui.QFont.StyleHint.TypeWriter)
    f.setPointSizeF(11)
    p.setFont(f)
    p.setPen(QtGui.QColor("black"))
    if n:
        p.drawText(int(7.0 * 72), int(0.5 * 72), f"{n + 1}.")
    y = 1.0 * 72
    k = 0
    while k < len(page):
        row = page[k]
        if row is None:
            y += 12
            k += 1
            continue
        x, t = row
        p.drawText(int(x * 72), int(y), t)
        if x == 1.0 and k + 1 < len(page) and page[k + 1] is not None and page[k + 1][0] == 1.5:
            # a scene number and its heading on one line, the number again on the right
            p.drawText(int(1.5 * 72), int(y), page[k + 1][1])
            p.drawText(int(7.3 * 72), int(y), t)
            k += 1
        y += 12
        k += 1


def kinds(sc):
    return [l["kind"] for l in sc["lines"]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    from PySide6 import QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])  # noqa: F841

    e = Engine()

    def read(path="", text="", **how):
        """A script as the engine reads it, nothing kept."""
        return e.load_script(path=path, text=text, dry_run=True, **how)["read"]

    def file(name, text):
        path = os.path.join(a.dir, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    print("== Fountain")
    got = read(file("kitchen.fountain", FOUNTAIN))
    scs = got["scenes"]
    c.expect(got["title"] == "The Kitchen" and got["kind"] == "fountain" and [s["number"] for s in scs] == ["36", "37"] and scs[0]["heading"] == "INT. KITCHEN - NIGHT",
             f"title, two scenes numbered from #36# and #37# ({got['title']}, {[(s['number'], s['heading']) for s in scs]})")
    c.expect(kinds(scs[0]) == ["heading", "action", "character", "dialogue", "character", "parenthetical", "dialogue", "character", "dialogue", "transition"],
             f"each line's kind, the note and boneyard left out ({kinds(scs[0])})")
    jane = scs[0]["lines"][6]
    c.expect(jane["who"] == "JANE" and jane["text"] == "You said you'd be home by nine." and scs[0]["lines"][3]["who"] == "TOM",
             f"dialogue on two lines made one, said by JANE; TOM (V.O.) is TOM ({jane})")
    c.expect(scs[0]["lines"][7].get("dual") and scs[0]["lines"][7]["text"] == "TOM", "dual dialogue marked, the ^ taken off")
    c.expect(scs[0]["pages"] == ["1"] and scs[1]["pages"] == ["2"], f"=== starts a new page ({scs[0]['pages']}, {scs[1]['pages']})")

    print("== Final Draft")
    got = read(file("kitchen.fdx", FDX))
    scs = got["scenes"]
    c.expect(got["title"] == "The Kitchen" and [s["number"] for s in scs] == ["36", "37"] and [s["pages"] for s in scs] == [["41"], ["42"]],
             f"title, scene numbers and Final Draft's pages ({[(s['number'], s['pages']) for s in scs]})")
    c.expect(kinds(scs[0]) == ["heading", "action", "character", "dialogue", "character", "parenthetical", "dialogue", "transition"]
             and scs[0]["lines"][6]["text"] == "You said you'd be home by nine." and scs[0]["lines"][6]["who"] == "JANE",
             f"each paragraph by its type, styled runs joined ({kinds(scs[0])})")
    c.expect(got["kind"] == "fdx" and read(file("kitchen.xml", FDX))["kind"] == "fdx", "known by its name, and by what is in it")

    print("== a PDF")
    pdf = os.path.join(a.dir, "kitchen.pdf")
    write_pdf(pdf, [PAGE1, PAGE2])
    got = read(pdf)
    scs = got["scenes"]
    c.expect([s["number"] for s in scs] == ["36", "37"] and [s["heading"] for s in scs] == ["INT. KITCHEN - NIGHT", "EXT. STREET - CONTINUOUS"],
             f"headings, their numbers taken from either side ({[(s['number'], s['heading']) for s in scs]})")
    c.expect(kinds(scs[0]) == ["heading", "action", "character", "dialogue", "character", "parenthetical", "dialogue", "transition"],
             f"each line's kind by where it sits; (MORE) and the carried-over JANE (CONT'D) gone ({kinds(scs[0])})")
    sp = scs[0]["lines"][6]
    c.expect(sp["text"] == "You said you'd be home by nine. You always say nine. And it's always ten." and sp["who"] == "JANE" and sp["page"] == "1",
             f"a speech broken by the page read as one line, on the page it starts ({sp})")
    c.expect(scs[0]["lines"][1]["text"] == "Rain on the window. JANE (40s) stirs a pot that has long since boiled dry.", "an action paragraph's lines joined")
    c.expect(scs[0]["pages"] == ["1", "2"] and scs[1]["pages"] == ["2"], f"pages by the printed numbers, scene 36 running onto page 2 ({scs[0]['pages']}, {scs[1]['pages']})")
    c.expect(got["pdf_pages"] == {"1": 0, "2": 1} and got["scanned"] == 0 and got["title"] == "kitchen", f"each printed page's place in the file, and the file's name for a title ({got['pdf_pages']})")

    alone = read(pdf, pdf_tool="qt")  # as on a machine without poppler's pdftotext
    same = [(x["number"], x["heading"], kinds(x), [l["text"] for l in x["lines"]]) for x in alone["scenes"]] == \
        [(x["number"], x["heading"], kinds(x), [l["text"] for l in x["lines"]]) for x in scs]
    c.expect(same, f"without pdftotext, the Qt worker alone reads it the same ({[(x['number'], kinds(x)) for x in alone['scenes']]})")
    tool = shutil.which("pdftotext")  # another program has the name too (Xpdf's, which Git for Windows carries)
    if tool and "poppler" in subprocess.run([tool, "-v"], capture_output=True, text=True).stderr.lower():
        c.expect(read(pdf, pdf_tool="poppler")["scenes"] == scs, "told to read it with poppler: the same")
    try:
        read(file("not.pdf", "this is no PDF"))
        c.expect(False, "a file that is no PDF: refused")
    except Exception as ex:  # noqa: BLE001
        c.expect("couldn't be opened" in str(ex) or "no text" in str(ex), f"a file that is no PDF: refused, saying why ({ex})")

    print("== a PDF that is mostly talk, its heading naming the place first")
    talk = [(1.27, "16. HARBOR (OLD TOWN). FISHERMEN WALK. EXT. DAY"), None,
            (1.27, "Tom and Ben talk to each other a few steps along the quay"), (1.27, "from her."), None]
    for who, said in (("BEN", ["I was here before you."]), ("TOM", ["Oh... No. You don't get to say", "that again. Besides, she waved", "at me first."]),
                      ("BEN", ["Sure, sure... That was a gull. You", "were dozing."]), ("TOM", ["Fine, fine. Let's toss a coin."]),
                      ("BEN", ["Fine. Have you got a coin?"]), ("TOM", ["No. You?"]), ("JUNE (OFF)", ["So they both tried. After a week of", "getting in each other's way, they ended", "up sharing the boat."])):
        talk += [(4.1, who)] + [(2.65, line) for line in said] + [None]
    pdf2 = os.path.join(a.dir, "talk.pdf")
    write_pdf(pdf2, [talk])
    for name, page in (("with its heading", talk), ("with no heading to go by", talk[2:])):
        write_pdf(pdf2, [page])
        scs2 = read(pdf2)["scenes"]
        said = [(l["who"], l["text"]) for x in scs2 for l in x["lines"] if l["kind"] == "dialogue"]
        action = [l["text"] for x in scs2 for l in x["lines"] if l["kind"] == "action"]
        c.expect(len(said) == 7 and said[1] == ("TOM", "Oh... No. You don't get to say that again. Besides, she waved at me first.") and said[6][0] == "JUNE"
                 and action == ["Tom and Ben talk to each other a few steps along the quay from her."],
                 f"{name}: the margin is where the action starts, not where most lines do; the speeches are dialogue, each with who says it ({said[:2]}, {action})")
    write_pdf(pdf2, [talk])
    scs2 = read(pdf2)["scenes"]
    c.expect(len(scs2) == 1 and scs2[0]["number"] == "16" and scs2[0]["heading"] == "HARBOR (OLD TOWN). FISHERMEN WALK. EXT. DAY",
             f"its heading is one, EXT. coming last, and the number written first is the scene's ({[(x['number'], x['heading']) for x in scs2]})")

    print("== a scanned PDF")
    scan = os.path.join(a.dir, "kitchen_scanned.pdf")
    write_pdf(scan, [PAGE1, PAGE2], scanned=True)
    try:
        read(scan, ocr=False)
        c.expect(False, "without reading the pictures: refused")
    except Exception as ex:  # noqa: BLE001
        c.expect("no text was found in this PDF: its pages are pictures" in str(ex), f"without reading the pictures: refused, saying why ({ex})")
    if shutil.which("tesseract"):
        got = read(scan)
        scs = got["scenes"]
        heads = [s["heading"] for s in scs]
        speech = next((l for l in scs[0]["lines"] if l["kind"] == "dialogue" and l.get("who") == "JANE"), {}) if scs else {}
        letters = [re.sub(r"[^A-Z]", "", h) for h in heads]  # tesseract may lose a dash
        c.expect(got["scanned"] == 2 and "INTKITCHENNIGHT" in letters and "always ten" in speech.get("text", ""),
                 f"read from the pictures with tesseract: the scenes and JANE's speech ({heads}, {speech.get('text')!r})")
    else:
        try:
            read(scan)
            c.expect(False, "tesseract not installed: refused")
        except Exception as ex:  # noqa: BLE001
            c.expect("install tesseract" in str(ex), f"tesseract not installed: refused, saying what to install ({ex})")

    print("== pasted")
    laid = "\n".join(
        [" " * 50 + "41.", "", "36   INT. KITCHEN - NIGHT" + " " * 30 + "36", "", "     Rain on the window.", "",
         " " * 27 + "JANE", " " * 21 + "(not turning)", " " * 15 + "You said you'd be home", " " * 15 + "by nine.", "", " " * 50 + "CUT TO:"])
    got = read(text=laid)
    sc = got["scenes"][0]
    c.expect(sc["number"] == "36" and kinds(sc) == ["heading", "action", "character", "parenthetical", "dialogue", "transition"]
             and sc["lines"][4]["text"] == "You said you'd be home by nine." and sc["pages"] == ["41"],
             f"text laid out with spaces, read by where its lines start ({kinds(sc)}, {sc['pages']})")
    got = read(text=FOUNTAIN)
    c.expect(len(got["scenes"]) == 2 and got["kind"] == "text", "pasted Fountain read as Fountain")
    try:
        read(text="nothing that is a script\n")
        c.expect(False, "no script pasted: refused")
    except Exception as ex:  # noqa: BLE001
        c.expect("no script was found" in str(ex), f"no script pasted: refused ({ex})")

    print("PASS" if not c.failures else f"FAIL ({len(c.failures)})")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
