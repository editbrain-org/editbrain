use timeline::format::FormatChange;
use timeline::{Change, Project, Value};

#[test]
fn a_renamed_sequence_has_one_name_and_undo_gives_the_old_one_back() {
    let mut p = Project::new();
    let (seq, _) = p.add_sequence_as("First Cut", (24000, 1001), &FormatChange::default()).unwrap();
    let rename = Change::SetProp { target: seq, key: "editbrain.name".into(), value: Some(Value::Text("Sc 36 First Pass".into())) };
    let applied = p.apply_changes(&[rename]).unwrap();
    assert_eq!(p.sequence(seq).unwrap().name, "Sc 36 First Pass");
    p.apply_changes(&applied.undo).unwrap();
    assert_eq!(p.sequence(seq).unwrap().name, "First Cut");

    // A project saved with the two names apart takes the renamed one as it loads.
    let mut s = p.sequence(seq).unwrap().clone();
    s.props.insert("editbrain.name".into(), Value::Text("Sc 36 First Pass".into()));
    s.name = "First Cut".into();
    let mut q = Project::new();
    q.apply_changes(&[Change::AddSequence(s)]).unwrap();
    assert_eq!(q.sequence(seq).unwrap().name, "Sc 36 First Pass");
}
