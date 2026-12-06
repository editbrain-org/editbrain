//! Command and state stream messages generated from `proto/`.

pub mod v1 {
    include!(concat!(env!("OUT_DIR"), "/editbrain.v1.rs"));
}

impl From<media::time::Time> for v1::Time {
    fn from(t: media::time::Time) -> Self {
        v1::Time { num: t.num(), den: t.den() }
    }
}

impl TryFrom<v1::Time> for media::time::Time {
    type Error = &'static str;
    fn try_from(t: v1::Time) -> Result<Self, Self::Error> {
        if t.den <= 0 {
            return Err("time denominator must be positive");
        }
        Ok(media::time::Time::new(t.num, t.den))
    }
}

#[cfg(test)]
mod tests {
    use super::v1::*;
    use prost::Message;

    #[test]
    fn command_round_trips() {
        let cmd = Command {
            id: 7,
            transaction: 0,
            kind: Some(command::Kind::Seek(Seek { to: Some(Time { num: 1001, den: 24000 }) })),
        };
        let bytes = cmd.encode_to_vec();
        assert_eq!(Command::decode(bytes.as_slice()).unwrap(), cmd);
    }
}
