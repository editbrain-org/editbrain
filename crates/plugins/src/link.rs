//! The engine's connection to a plugin host on Windows (docs/windows.md, "Audio plugins on
//! Windows"): the host's stdin and stdout, anonymous pipes private to the two processes.
//! An anonymous pipe can't be read with a timeout or peeked without waiting, which the
//! engine does with Linux's socket, so a thread reads whatever the host writes into a queue:
//! a read waits on the queue for at most the timeout set, a peek looks at what is there, and
//! the host's end (its stdout closed: the process gone) is the queue's end.

use std::collections::VecDeque;
use std::io::{self, Read, Write};
use std::process::{ChildStdin, ChildStdout};
use std::sync::mpsc::{Receiver, RecvTimeoutError, TryRecvError, channel};
use std::time::Duration;

pub struct Link {
    to_host: ChildStdin,
    from_host: Receiver<Vec<u8>>,
    /// What has come and not been read yet.
    have: VecDeque<u8>,
    timeout: Option<Duration>,
    /// The host's stdout has closed.
    ended: bool,
}

impl Link {
    pub fn new(to_host: ChildStdin, mut from: ChildStdout) -> io::Result<Link> {
        let (tx, from_host) = channel();
        std::thread::Builder::new().name("plughost-in".into()).spawn(move || {
            let mut buf = vec![0u8; 64 << 10];
            loop {
                match from.read(&mut buf) {
                    Ok(0) | Err(_) => break,
                    Ok(n) => {
                        if tx.send(buf[..n].to_vec()).is_err() {
                            break;
                        }
                    }
                }
            }
        })?;
        Ok(Link { to_host, from_host, have: VecDeque::new(), timeout: None, ended: false })
    }

    /// Reads wait at most `t` (None: as long as it takes), as a socket's.
    pub fn set_read_timeout(&mut self, t: Option<Duration>) -> io::Result<()> {
        self.timeout = t;
        Ok(())
    }

    /// Writes to the host's stdin aren't timed (its pipe takes what fits, the host reading
    /// as it goes); kept for the socket's calls.
    pub fn set_write_timeout(&mut self, _: Option<Duration>) -> io::Result<()> {
        Ok(())
    }

    /// Everything that has come by now, taken into `have` without waiting.
    fn take_now(&mut self) {
        loop {
            match self.from_host.try_recv() {
                Ok(b) => self.have.extend(b),
                Err(TryRecvError::Empty) => break,
                Err(TryRecvError::Disconnected) => {
                    self.ended = true;
                    break;
                }
            }
        }
    }

    /// How many bytes, up to `buf.len()`, have come, copied without taking them or waiting:
    /// Some(0) once the host has gone, None while nothing has come (as
    /// platform::ipc::peek_now on Linux's socket).
    pub fn peek_now(&mut self, buf: &mut [u8]) -> Option<usize> {
        self.take_now();
        if self.have.is_empty() {
            return self.ended.then_some(0);
        }
        let n = buf.len().min(self.have.len());
        for (d, s) in buf.iter_mut().zip(self.have.iter()) {
            *d = *s;
        }
        Some(n)
    }
}

impl Read for Link {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        if buf.is_empty() {
            return Ok(0);
        }
        self.take_now();
        if self.have.is_empty() {
            if self.ended {
                return Ok(0);
            }
            let got = match self.timeout {
                Some(t) => self.from_host.recv_timeout(t).map_err(|e| match e {
                    RecvTimeoutError::Timeout => io::Error::new(io::ErrorKind::TimedOut, "the plugin host didn't answer in time"),
                    RecvTimeoutError::Disconnected => io::Error::from(io::ErrorKind::UnexpectedEof),
                }),
                None => self.from_host.recv().map_err(|_| io::Error::from(io::ErrorKind::UnexpectedEof)),
            };
            match got {
                Ok(b) => self.have.extend(b),
                Err(e) if e.kind() == io::ErrorKind::UnexpectedEof => {
                    self.ended = true;
                    return Ok(0);
                }
                Err(e) => return Err(e),
            }
        }
        let n = buf.len().min(self.have.len());
        for (d, s) in buf.iter_mut().zip(self.have.drain(..n)) {
            *d = s;
        }
        Ok(n)
    }
}

impl Write for Link {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        self.to_host.write(buf)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.to_host.flush()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::process::{Command, Stdio};

    /// Through a child that answers a line it is given at once (PowerShell, writing it back
    /// and flushing): what is written comes back; a read waits at most its timeout; a peek
    /// doesn't wait; the child's end is the end.
    #[test]
    fn a_child_answers_over_its_stdin_and_stdout() {
        let echo = "$l = [Console]::In.ReadLine(); [Console]::Out.Write($l); [Console]::Out.Flush()";
        let mut child = Command::new("powershell").args(["-NoProfile", "-Command", echo]).stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
        let mut l = Link::new(child.stdin.take().unwrap(), child.stdout.take().unwrap()).unwrap();
        let mut b = [0u8; 4];
        assert_eq!(l.peek_now(&mut b), None, "nothing yet, without waiting");
        l.set_read_timeout(Some(Duration::from_millis(200))).unwrap();
        let t = std::time::Instant::now();
        assert_eq!(l.read(&mut b).unwrap_err().kind(), io::ErrorKind::TimedOut);
        assert!(t.elapsed() < Duration::from_secs(2));
        l.write_all(b"ping\r\n").unwrap();
        l.flush().unwrap();
        l.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
        let mut got = [0u8; 4];
        l.read_exact(&mut got).unwrap();
        assert_eq!(&got, b"ping");
        // The child ended: the end of the stream, as a socket's.
        child.wait().unwrap();
        let mut more = [0u8; 1];
        assert_eq!(l.read(&mut more).unwrap(), 0);
        assert_eq!(l.peek_now(&mut more), Some(0), "the end, seen without waiting");
    }
}
