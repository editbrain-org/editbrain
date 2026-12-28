"""The Settings panel: every setting, on a page of its own after the one in front, sized
with the rest of the layout rather than a window floating over it (a window popping up in
the middle of the screen, not sizable, looks bad). Edit ▸ Settings… (Ctrl+,) and every
way into Settings bring it forward, at the area asked for; Escape goes back to where you
were, its page kept; closing its tab closes it. The settings themselves are settings.py's."""

from editbrain import registry
from editbrain import text as TX


@registry.panel("settings", "Settings")
class SettingsPanel(registry.Panel):
    keys = {"escape": "settings.back"}

    def more_menu(self, at):
        """⋯: the panel's menu."""
        from editbrain_shell import menus as M
        m = M.Menu(self.ctx, "settings", TX.tr("Settings"), help="panel/settings", parent=self.ctx._host)
        m.command("settings.back", TX.tr("Back to where you were"))
        m.exec(at)
        return True

    @registry.panel_action("settings.back", "Back to where you were")
    def back(self):
        """The panel that had the keys before Settings came forward has them again, its
        page in front (the timeline's, if that one has gone)."""
        sh = self.shell
        before = getattr(sh, "settings_came_from", None)
        if before is not None and before in sh.widgets and sh.widgets[before].panel["kind"] != "settings":
            sh.show_panel(before)
        elif "timeline" in sh.widgets:
            sh.go_to_kind("timeline")

    def build(self):
        from editbrain_shell import settings as ST
        self.shell = self.ctx._shell
        self.w = ST.SettingsWindow(self.shell, embedded=True)
        self.shell.settings_window = self.w
        self.w.open()
        import time
        self.w.built_at = time.monotonic()  # read just now: the open that follows doesn't read again
        return self.w

    def close(self):
        if getattr(self.shell, "settings_window", None) is self.w:
            self.shell.settings_window = None
