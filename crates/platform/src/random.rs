//! Random bytes from the system (getrandom: /dev/urandom's source on Linux, the system's
//! generator on Windows and macOS), for ids that must not repeat between machines.

/// Fill `buf` with random bytes.
pub fn fill(buf: &mut [u8]) -> std::io::Result<()> {
    getrandom::fill(buf).map_err(|e| std::io::Error::other(format!("no random bytes: {e}")))
}

#[cfg(test)]
mod tests {
    #[test]
    fn two_draws_differ() {
        let (mut a, mut b) = ([0u8; 16], [0u8; 16]);
        super::fill(&mut a).unwrap();
        super::fill(&mut b).unwrap();
        assert_ne!(a, b);
    }
}
