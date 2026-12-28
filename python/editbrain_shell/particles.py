"""Particle clips (item 8, step 3: docs/tracking-particles-spec.md): a clip that plays no
file, its particles worked out by the engine from the document on it
("editbrain.particles", crates/particles) at every frame, so it scrubs and renders like
any clip. Bin ▸ New ▸ Particles… makes one from a look (rain, snow, sparks, embers,
lights, dust, muzzle flash), cut in at the record playhead above the cut like a title,
and opens the Particles panel on it."""

from editbrain import text as TX
from .actions import action

PROP = "editbrain.particles"


@action("particles.new", "New particles…")
def particles_new(ctx, look="", name=""):
    """A new particle clip (snow, rain, sparks, embers, lights, dust or a muzzle flash) in
    the bin used last, cut in at the record playhead above the cut like a title (one undo
    step), and the Particles panel opened on it. Its particles are worked out at every
    frame, so it plays, scrubs and renders like any clip; the panel sets where they come
    from (the whole frame, a point, a tracked point...) and how they move."""
    sh, e = ctx.shell, ctx.engine
    if not look:
        looks = [k for k in e.particles_looks() if not k["mine"]]
        picked = sh.pick(TX.tr("New particles"), TX.tr("Which look?"), [k["title"] for k in looks])
        if not picked:
            return None
        look = next(k["name"] for k in looks if k["title"] == picked)
    host = sh.widgets.get(sh.last_focused.get("bin")) or next((h for p, h in sh.widgets.items() if p.startswith("bin-")), None)
    b = getattr(getattr(host, "instance", None), "bin", 0) if host is not None else 0
    # Cut in above the cut like a title, where the record monitor has a sequence and is still.
    made = e.make_particles(look, name=name, bin=b, cut_in=True)
    clip = made["clip"]
    if not made["cut"]:
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
    from editbrain_shell.actions import Context, run
    run(Context(sh, None), "window.particles")
    return clip
