//! Stabilization's commands (docs/compositing-audio-spec.md, step 9; crate::stabilize):
//! SetStabilize and GetStabilize. The analysis is a pass (StartPass kind "stabilize").

use text::{tx, tx_later};
use anyhow::{Result, anyhow, ensure};
use serde_json::{Value as Json, json};
use timeline::Change;

use super::{Controller, v1};
use crate::stabilize as S;

fn shown(m: &S::Sim) -> Json {
    json!([m[0], m[1], m[2].to_degrees(), m[3].exp()])
}

impl Controller {
    /// SetStabilize.
    pub(super) fn set_stabilize(&mut self, x: &v1::SetStabilize) -> Result<(u64, String)> {
        let p = self.editing.playing()?;
        let (track, it) = p.item(x.item)?;
        ensure!(track.kind == timeline::TrackKind::Video, tx!("item {item} isn't a picture", item = x.item));
        let timeline::Source::Clip { clip, .. } = &it.source else { return Err(anyhow!(tx!("item {item} plays no clip", item = x.item))) };
        let clip = *clip;
        let v: Json = if x.settings_json.trim().is_empty() { json!({}) } else { serde_json::from_str(&x.settings_json).map_err(|e| anyhow!(tx!("settings_json: {e}")))? };
        let value = if v.is_null() {
            None
        } else {
            let s = S::Settings::of(&it.props).unwrap_or_default().merged(&v)?;
            if s.track != 0 {
                let a = p.annotations.get(&s.track).ok_or_else(|| anyhow!(tx!("no track {track}", track = s.track)))?;
                ensure!(a.kind == timeline::tracks::PLANE && a.target == clip, tx!("track {track} isn't a stabilize (plane) track of the item's clip", track = s.track));
            }
            serde_json::from_value(s.to_json()).ok()
        };
        let label = crate::editing::step_name(&x.label, if value.is_none() { tx_later!("Stabilize off") } else { tx_later!("Stabilize") });
        let changes = vec![Change::SetProp { target: x.item, key: S::PROP.into(), value }];
        let apply = v1::ApplyChanges { label, changes_json: serde_json::to_string(&changes)? };
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        Ok((0, String::new()))
    }

    /// GetStabilize.
    pub(super) fn get_stabilize(&mut self, q: &v1::GetStabilize) -> Result<Json> {
        let p = self.editing.playing()?;
        let it = p.item(q.item)?.1.clone();
        let settings = S::Settings::of(&it.props);
        let p = self.editing.playing()?;
        let size = crate::playback::item_picture_size(p, &it, &mut self.media).map(|(w, h)| [w as f64, h as f64]);
        let p = self.editing.playing()?;
        let c = match (&settings, size) {
            (Some(s), Some(size)) => S::correction(p, &S::Settings { on: true, ..s.clone() }, size),
            _ => None,
        };
        let mut out = json!({"settings": settings.as_ref().map(|s| s.to_json()), "size": size, "analysed": c.is_some()});
        if let (Some(c), Some(s)) = (c, &settings) {
            out["first"] = json!(c.first);
            out["motion"] = c.motion.iter().map(shown).collect();
            out["smooth"] = c.smooth.iter().map(shown).collect();
            out["correction"] = c.per.iter().map(shown).collect();
            out["need"] = json!(c.need);
            out["zoom"] = json!(c.zoom);
            out["over"] = json!(s.crop && c.need > s.max_zoom + 1e-9);
            // The frames whose edges show at the most zoom allowed.
            out["frames_over"] = json!(if s.crop { c.per.iter().filter(|p| S::need_zoom(p, c.size) > s.max_zoom + 1e-9).count() } else { 0 });
        }
        Ok(out)
    }
}
