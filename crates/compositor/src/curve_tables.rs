//! Corrections' curves as layers name them: sampled tables (media::curves::Tables) kept
//! by a number while something holds them. Curves change with every move of a point, so
//! unlike the LUTs a table goes when the last thing holding it lets go, and the
//! compositors drop its texture then.

use std::collections::HashMap;
use std::hash::{Hash, Hasher};
use std::sync::{Arc, Mutex, OnceLock, Weak};

use media::curves::Tables;

/// A table registered: its number is good while this is held.
#[derive(Debug)]
pub struct Held {
    pub id: u32,
    key: u64,
}

impl Drop for Held {
    fn drop(&mut self) {
        let mut t = table().lock().unwrap();
        t.tables.remove(&self.id);
        if t.by_key.get(&self.key).is_some_and(|w| w.strong_count() == 0) {
            t.by_key.remove(&self.key);
        }
    }
}

#[derive(Default)]
struct Registry {
    next: u32,
    tables: HashMap<u32, Arc<Tables>>,
    by_key: HashMap<u64, Weak<Held>>,
}

fn table() -> &'static Mutex<Registry> {
    static T: OnceLock<Mutex<Registry>> = OnceLock::new();
    T.get_or_init(Default::default)
}

fn key_of(t: &Tables) -> u64 {
    let mut h = std::collections::hash_map::DefaultHasher::new();
    for row in &t.rows {
        for v in row {
            v.to_bits().hash(&mut h);
        }
    }
    h.finish()
}

/// Register curves for layers to name (never 0, which is none). The same curves held
/// already are the same number.
pub fn register(tables: Tables) -> Arc<Held> {
    let key = key_of(&tables);
    let mut t = table().lock().unwrap();
    if let Some(held) = t.by_key.get(&key).and_then(Weak::upgrade)
        && t.tables.get(&held.id).is_some_and(|have| **have == tables)
    {
        return held;
    }
    t.next += 1;
    let held = Arc::new(Held { id: t.next, key });
    t.tables.insert(held.id, Arc::new(tables));
    t.by_key.insert(key, Arc::downgrade(&held));
    held
}

pub fn get(id: u32) -> Option<Arc<Tables>> {
    table().lock().unwrap().tables.get(&id).cloned()
}

#[cfg(test)]
mod tests {
    use super::*;
    use media::curves::{Curve, Curves};

    #[test]
    fn a_table_is_kept_while_held_and_the_same_curves_are_one() {
        let curves = Curves { master: Curve::new(&[[0.5, 0.123]]), ..Default::default() };
        let a = register(curves.tables());
        let b = register(curves.tables());
        assert_eq!(a.id, b.id, "the same curves, the same number");
        let id = a.id;
        assert!(get(id).is_some());
        drop(a);
        assert!(get(id).is_some(), "still held");
        drop(b);
        assert!(get(id).is_none(), "gone with the last holder");
        let c = register(curves.tables());
        assert_ne!(c.id, id, "a number is not used again");
    }
}
