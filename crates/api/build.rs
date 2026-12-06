fn main() -> Result<(), Box<dyn std::error::Error>> {
    let fds = protox::compile(
        ["editbrain/v1/commands.proto", "editbrain/v1/state.proto", "editbrain/v1/control.proto", "editbrain/v1/stream.proto", "editbrain/v1/wire.proto"],
        ["../../proto"],
    )?;
    prost_build::compile_fds(fds)?;
    println!("cargo:rerun-if-changed=../../proto");
    Ok(())
}
