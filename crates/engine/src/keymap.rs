//! Which keys in the viewer window do what. J, K and L are only the starting set: any
//! key, with modifiers, can be bound to any action through `SetKeyBindings`.
//!
//! A key is written as modifiers then the key, joined by `+`, lowercase:
//! `l`, `shift+l`, `ctrl+alt+space`, `arrowright`, `f5`. Modifiers are `ctrl`, `alt`,
//! `shift` and `super`. Characters are the character the key types without shift;
//! named keys use winit's names (`space`, `arrowleft`, `home`, `f1`...).
//!
//! `Hold` is how keys held together play: the same for the viewer window's keys and a
//! client's (`KeyInput`), so every interface feels the same.

use text::tx;
use std::collections::{BTreeMap, HashSet};
use std::hash::Hash;

use anyhow::{Result, bail};
use api::v1::{self, command::Kind as K};
use winit::keyboard::{Key, ModifiersState, NamedKey};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Action {
    ShuttleForward,
    ShuttleBack,
    Stop,
    Play,
    StepForward,
    StepBack,
    ShowOriginals,
    FullScreen,
}

impl Action {
    pub const ALL: [Action; 8] =
        [Action::ShuttleForward, Action::ShuttleBack, Action::Stop, Action::Play, Action::StepForward, Action::StepBack, Action::ShowOriginals, Action::FullScreen];

    pub fn name(self) -> &'static str {
        match self {
            Action::ShuttleForward => "shuttle_forward",
            Action::ShuttleBack => "shuttle_back",
            Action::Stop => "stop",
            Action::Play => "play",
            Action::StepForward => "step_forward",
            Action::StepBack => "step_back",
            Action::ShowOriginals => "show_originals",
            Action::FullScreen => "full_screen",
        }
    }

    pub fn parse(s: &str) -> Option<Action> {
        Action::ALL.into_iter().find(|a| a.name() == s)
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct KeyMap(pub BTreeMap<String, Action>);

impl Default for KeyMap {
    fn default() -> Self {
        KeyMap(
            [
                ("l", Action::ShuttleForward),
                ("j", Action::ShuttleBack),
                ("k", Action::Stop),
                ("space", Action::Play),
                ("arrowright", Action::StepForward),
                ("arrowleft", Action::StepBack),
                ("ctrl+shift+f", Action::FullScreen),
            ]
            .into_iter()
            .map(|(k, a)| (k.to_string(), a))
            .collect(),
        )
    }
}

const MODIFIERS: [&str; 4] = ["ctrl", "alt", "shift", "super"];

/// A key written any way (`Shift+L`, `alt + ctrl+F5`) in its one canonical form.
pub fn canonical(key: &str) -> Result<String> {
    let parts: Vec<String> = key.split('+').map(|p| p.trim().to_lowercase()).collect();
    let Some((name, mods)) = parts.split_last() else { bail!(tx!("empty key")) };
    if name.is_empty() {
        bail!(tx!("key {key:?} has no key after its modifiers"));
    }
    for m in mods {
        if !MODIFIERS.contains(&m.as_str()) {
            bail!(tx!("unknown modifier {m:?} in {key:?} (use ctrl, alt, shift, super)"));
        }
    }
    let name = if name == "control" { "ctrl" } else { name.as_str() };
    let mut out: Vec<&str> = MODIFIERS.iter().copied().filter(|m| mods.iter().any(|x| x == m) && *m != name).collect();
    out.push(name);
    Ok(out.join("+"))
}

/// The canonical name of a key press, to look up in a `KeyMap`.
pub fn press_name(key: &Key, mods: ModifiersState) -> Option<String> {
    let name = match key {
        Key::Character(c) => c.to_lowercase(),
        // A modifier on its own is a key too (hold shift as stop): named as its modifier.
        Key::Named(NamedKey::Control) => "ctrl".into(),
        Key::Named(NamedKey::Alt) => "alt".into(),
        Key::Named(NamedKey::Shift) => "shift".into(),
        Key::Named(NamedKey::Super | NamedKey::Meta) => "super".into(),
        Key::Named(n) => format!("{n:?}").to_lowercase(),
        _ => return None,
    };
    let mut out = String::new();
    for (on, m) in [(mods.control_key(), "ctrl"), (mods.alt_key(), "alt"), (mods.shift_key(), "shift"), (mods.super_key(), "super")] {
        if on && m != name {
            out += m;
            out += "+";
        }
    }
    Some(out + &name)
}

/// What a key press does, by `Hold`.
#[derive(Debug, PartialEq, Eq)]
pub enum Press {
    /// Nothing (a held shuttle key repeating, which must not keep speeding up).
    Ignore,
    /// Hold stop and tap a shuttle key: a frame that way.
    Step(i64),
    /// ... and keep it down until it repeats: play slowly that way until either is let go.
    Slow(i64),
    /// The action itself.
    Run(Action),
}

/// The command a press runs, if any: full screen is the window's own business (None).
pub fn press_command(p: Press) -> Option<K> {
    Some(match p {
        Press::Ignore | Press::Run(Action::FullScreen) => return None,
        Press::Step(dir) => K::Step(v1::Step { frames: dir }),
        Press::Slow(dir) => K::SetRate(v1::SetRate { num: dir, den: SLOW_PLAY_DEN }),
        Press::Run(a) => match a {
            Action::ShuttleForward => K::Shuttle(v1::Shuttle { direction: 1 }),
            Action::ShuttleBack => K::Shuttle(v1::Shuttle { direction: -1 }),
            Action::Stop => K::Shuttle(v1::Shuttle { direction: 0 }),
            Action::Play => K::SetRate(v1::SetRate { num: 1, den: 1 }),
            Action::StepForward => K::Step(v1::Step { frames: 1 }),
            Action::StepBack => K::Step(v1::Step { frames: -1 }),
            Action::ShowOriginals => K::SetProxy(v1::SetProxy { toggle_originals: true, ..Default::default() }),
            Action::FullScreen => unreachable!(),
        },
    })
}

/// Hold stop and a shuttle key: play at 1/SLOW_PLAY_DEN speed.
pub const SLOW_PLAY_DEN: i64 = 4;

/// Keys held down, by whatever names the keys (a window's physical key, a client's
/// key name): while one bound to stop is held, the shuttle keys step a frame instead
/// (hold K, tap J or L), and held until they repeat they play slowly, so the hand never
/// leaves J, K and L.
#[derive(Default)]
pub struct Hold<K: Eq + Hash + Clone> {
    stop_held: HashSet<K>,
    /// The shuttle key held with stop for slow play, until it or stop is let go.
    slow: Option<K>,
}

impl<K: Eq + Hash + Clone> Hold<K> {
    pub fn new() -> Self {
        Hold { stop_held: HashSet::new(), slow: None }
    }

    /// Whether a stop key is held now (a shuttle key bound with modifiers counts bare).
    pub fn stopping(&self) -> bool {
        !self.stop_held.is_empty()
    }

    pub fn press(&mut self, action: Action, key: K, repeat: bool) -> Press {
        if action == Action::Stop {
            self.stop_held.insert(key);
        } else if self.stopping()
            && let Some(dir) = match action {
                Action::ShuttleForward => Some(1),
                Action::ShuttleBack => Some(-1),
                _ => None,
            }
        {
            if !repeat {
                return Press::Step(dir);
            }
            if self.slow.is_none() {
                self.slow = Some(key);
                return Press::Slow(dir);
            }
            return Press::Ignore;
        }
        // A held key repeats steps, but must not keep stepping up the shuttle speed.
        if repeat && !matches!(action, Action::StepForward | Action::StepBack) {
            return Press::Ignore;
        }
        Press::Run(action)
    }

    /// A key let go: true if slow play should stop.
    pub fn release(&mut self, key: &K) -> bool {
        let was_stop = self.stop_held.remove(key);
        if self.slow.is_some() && (was_stop || self.slow.as_ref() == Some(key)) {
            self.slow = None;
            return true;
        }
        false
    }

    /// The keyboard went elsewhere: every key counts as let go. True if slow play should stop.
    pub fn lost(&mut self) -> bool {
        self.stop_held.clear();
        self.slow.take().is_some()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn keys_are_canonical() {
        assert_eq!(canonical("Shift+L").unwrap(), "shift+l");
        assert_eq!(canonical("shift + ctrl+F5").unwrap(), "ctrl+shift+f5");
        assert!(canonical("hyper+l").is_err());
        assert_eq!(canonical("Control").unwrap(), "ctrl");
        assert_eq!(press_name(&Key::Named(NamedKey::Shift), ModifiersState::SHIFT).unwrap(), "shift");
        assert_eq!(press_name(&Key::Character("l".into()), ModifiersState::CONTROL).unwrap(), "ctrl+l");
        assert!(canonical("ctrl+").is_err());
    }

    #[test]
    fn presses_match_bindings() {
        let k = Key::Character("L".into());
        assert_eq!(press_name(&k, ModifiersState::SHIFT).unwrap(), canonical("shift+l").unwrap());
        let k = Key::Named(winit::keyboard::NamedKey::ArrowRight);
        assert_eq!(press_name(&k, ModifiersState::empty()).unwrap(), "arrowright");
    }

    #[test]
    fn hold_stop_and_shuttle() {
        let mut h: Hold<&str> = Hold::new();
        assert_eq!(h.press(Action::ShuttleForward, "l", false), Press::Run(Action::ShuttleForward));
        assert_eq!(h.press(Action::ShuttleForward, "l", true), Press::Ignore);
        assert!(!h.release(&"l"));
        assert_eq!(h.press(Action::Stop, "k", false), Press::Run(Action::Stop));
        assert_eq!(h.press(Action::ShuttleForward, "l", false), Press::Step(1));
        assert!(!h.release(&"l"));
        assert_eq!(h.press(Action::ShuttleBack, "j", false), Press::Step(-1));
        assert_eq!(h.press(Action::ShuttleBack, "j", true), Press::Slow(-1));
        assert_eq!(h.press(Action::ShuttleBack, "j", true), Press::Ignore);
        assert!(h.release(&"k"));
        assert!(!h.release(&"j"));
        assert_eq!(h.press(Action::StepForward, "arrowright", true), Press::Run(Action::StepForward));
        h.press(Action::Stop, "k", false);
        h.press(Action::ShuttleForward, "l", true);
        assert!(h.lost());
        assert!(!h.stopping());
    }
}
