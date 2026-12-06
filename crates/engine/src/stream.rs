//! The state stream: every change the engine makes, pushed to each client that
//! subscribed, whoever made it. The controller owns the hub and publishes from its own
//! thread after each request and on a short tick, so events come out in the order the
//! changes were made, and before the reply to the command that caused them.

use std::sync::mpsc::{Receiver, SyncSender, TrySendError, sync_channel};
use std::time::{Duration, Instant};

use api::v1::{self, event, server_message};

/// Events a subscriber may fall behind by before its events are dropped for a Resync.
const QUEUE: usize = 4096;

/// The fastest a subscriber may ask to be sent positions.
const MAX_POSITIONS_HZ: f64 = 120.0;

/// Microseconds of the system's monotonic clock, which other processes can read too.
pub fn now_us() -> i64 {
    platform::time::monotonic_us()
}

/// Where a subscriber's events go: the socket thread writing its connection.
pub fn channel() -> (SyncSender<v1::ServerMessage>, Receiver<v1::ServerMessage>) {
    sync_channel(QUEUE)
}

struct Sink {
    tx: SyncSender<v1::ServerMessage>,
    topics: Vec<String>,
    positions: Option<Duration>,
    /// When the next position is due, kept on a steady grid so the rate holds.
    next_position: Instant,
    seq: u64,
    /// Events were dropped; a Resync goes ahead of the next one that fits.
    lost: bool,
}

impl Sink {
    fn wants(&self, kind: &event::Kind) -> bool {
        let topic = match kind {
            event::Kind::Status(_) => "status",
            event::Kind::Transport(_) => "transport",
            event::Kind::Project(_) => "project",
            event::Kind::Command(_) => "commands",
            event::Kind::View(_) => "view",
            event::Kind::Preference(_) => "preferences",
            event::Kind::Media(_) => "media",
            event::Kind::Resync(_) => return true,
        };
        self.topics.is_empty() || self.topics.iter().any(|t| t == topic)
    }

    fn try_send(&mut self, kind: event::Kind, at_us: i64) -> Result<(), TrySendError<()>> {
        let ev = v1::Event { seq: self.seq + 1, at_us, kind: Some(kind) };
        self.tx.try_send(v1::ServerMessage { kind: Some(server_message::Kind::Event(ev)) }).map_err(|e| match e {
            TrySendError::Full(_) => TrySendError::Full(()),
            TrySendError::Disconnected(_) => TrySendError::Disconnected(()),
        })?;
        self.seq += 1;
        Ok(())
    }

    /// Send one event if this subscriber wants it; false once the client has gone.
    fn deliver(&mut self, kind: &event::Kind, at_us: i64) -> bool {
        self.deliver_if(kind, at_us, self.wants(kind))
    }

    fn deliver_if(&mut self, kind: &event::Kind, at_us: i64, wanted: bool) -> bool {
        if !wanted {
            return true;
        }
        if self.lost {
            match self.try_send(event::Kind::Resync(v1::Resync {}), at_us) {
                Ok(()) => self.lost = false,
                Err(TrySendError::Full(())) => return true,
                Err(TrySendError::Disconnected(())) => return false,
            }
        }
        match self.try_send(kind.clone(), at_us) {
            Ok(()) => true,
            Err(TrySendError::Full(())) => {
                self.lost = true;
                true
            }
            Err(TrySendError::Disconnected(())) => false,
        }
    }
}

#[derive(Default)]
pub struct Hub {
    sinks: Vec<Sink>,
    /// The last of each kind published, to send only what changed.
    /// The status last sent. Compared as a message, not as its bytes: its maps (media
    /// locations and their settings) are written in no fixed order, so the bytes of two
    /// equal statuses differ, and comparing those sent every status as changed.
    status: Option<v1::Status>,
    transport: Option<v1::Transport>,
    project: Option<(bool, String, u64)>,
}

/// A transport's state with the position left out while it moves, for telling a change
/// of state from the picture just moving on.
fn steady(t: &v1::Transport) -> v1::Transport {
    let mut t = t.clone();
    if t.motion_num != 0 {
        t.frame = 0;
        t.position = 0;
    }
    t
}

impl Hub {
    pub fn is_empty(&self) -> bool {
        self.sinks.is_empty()
    }

    /// A new subscriber, sent the state as it is now (whatever its topics).
    /// The hub's last published state becomes this snapshot, which the controller takes
    /// just after publishing, so nobody is sent a change twice.
    pub fn add(&mut self, tx: SyncSender<v1::ServerMessage>, sub: &v1::Subscribe, status: v1::Status, transport: v1::Transport, project: v1::ProjectUpdate) {
        self.status = Some(status.clone());
        self.transport = Some(transport.clone());
        self.project = Some((project.open, project.path.clone(), project.version));
        let hz = sub.positions_hz.min(MAX_POSITIONS_HZ);
        let mut sink = Sink {
            tx,
            topics: sub.topics.clone(),
            positions: (hz > 0.0).then(|| Duration::from_secs_f64(1.0 / hz)),
            next_position: Instant::now(),
            seq: 0,
            lost: false,
        };
        let now = now_us();
        let first = [event::Kind::Status(status), event::Kind::Transport(transport), event::Kind::Project(project)];
        // The state goes out whatever the topics: its arrival tells the client it is
        // subscribed, and nothing after it will be missed.
        if first.iter().all(|k| sink.deliver_if(k, now, true)) {
            self.sinks.push(sink);
        }
    }

    fn publish(&mut self, kind: event::Kind) {
        let now = now_us();
        self.sinks.retain_mut(|s| s.deliver(&kind, now));
    }

    /// The engine's settings and state, sent when any of it changes.
    pub fn status(&mut self, st: v1::Status) {
        if self.status.as_ref() != Some(&st) {
            self.status = Some(st.clone());
            self.publish(event::Kind::Status(st));
        }
    }

    /// The transport, sent when it starts, stops, seeks or changes speed, and to those
    /// who asked for positions as it moves.
    pub fn transport(&mut self, t: v1::Transport) {
        let changed = match &self.transport {
            None => true,
            Some(last) => steady(last) != steady(&t),
        };
        self.transport = Some(t.clone());
        let kind = event::Kind::Transport(t.clone());
        if changed {
            for s in &mut self.sinks {
                if let Some(every) = s.positions {
                    s.next_position = Instant::now() + every;
                }
            }
            self.publish(kind);
        } else if t.motion_num != 0 {
            let now = now_us();
            let at = Instant::now();
            self.sinks.retain_mut(|s| match s.positions {
                Some(every) if at >= s.next_position => {
                    s.next_position += every;
                    if s.next_position < at {
                        s.next_position = at + every; // fell behind: start the grid again
                    }
                    s.deliver(&kind, now)
                }
                _ => true,
            });
        }
    }

    /// The open project: sent with its updates when its version moves, and with
    /// reload set when a project is opened or closed.
    pub fn project(&mut self, key: (bool, String, u64), update: impl FnOnce() -> v1::ProjectUpdate, updates: impl FnOnce(u64) -> Option<String>) {
        if self.project.as_ref() == Some(&key) {
            return;
        }
        let mut p = update();
        let Some(last) = &self.project else {
            self.project = Some(key);
            return;
        };
        if last.0 && p.open && last.1 == p.path {
            match updates(last.2) {
                Some(json) => p.updates_json = json,
                None => p.reload = true,
            }
        } else {
            p.reload = true;
        }
        self.project = Some(key);
        self.publish(event::Kind::Project(p));
    }

    /// Send a waiting Resync to any subscriber that fell behind and has room again, so
    /// it learns at once rather than at the next change.
    pub fn catch_up(&mut self) {
        let now = now_us();
        self.sinks.retain_mut(|s| {
            if !s.lost {
                return true;
            }
            match s.try_send(event::Kind::Resync(v1::Resync {}), now) {
                Ok(()) => {
                    s.lost = false;
                    true
                }
                Err(TrySendError::Full(())) => true,
                Err(TrySendError::Disconnected(())) => false,
            }
        });
    }

    pub fn view(&mut self, v: v1::ViewUpdate) {
        self.publish(event::Kind::View(v));
    }

    pub fn media(&mut self, m: v1::MediaReplaced) {
        self.publish(event::Kind::Media(m));
    }

    pub fn preference(&mut self, p: v1::PreferenceUpdate) {
        self.publish(event::Kind::Preference(p));
    }

    pub fn command(&mut self, done: v1::CommandDone) {
        self.publish(event::Kind::Command(done));
    }
}
