"""The API reference, docs/api-reference.md, made from the protos' own comments.

    .venv/bin/python python/make_api_reference.py          # write it
    .venv/bin/python python/make_api_reference.py --check  # fail if stale or undocumented

The protos are the contract, so the reference is generated from them and never edited
by hand: every command (the Command oneof, in its order), every query with the reply
that answers it, the state stream's events, and every other message and enum, each
with its fields' types and comments. `--check` fails if any message, field, enum or
value has no comment, or if the file is not what the protos make now.
"""

import argparse
import os
import re
import subprocess
import sys
import tempfile

from google.protobuf import descriptor_pb2

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "docs", "api-reference.md")
PROTOS = os.path.join(ROOT, "proto", "editbrain", "v1")
PACKAGE = ".editbrain.v1."

SCALARS = {
    descriptor_pb2.FieldDescriptorProto.TYPE_DOUBLE: "double",
    descriptor_pb2.FieldDescriptorProto.TYPE_FLOAT: "float",
    descriptor_pb2.FieldDescriptorProto.TYPE_INT64: "int64",
    descriptor_pb2.FieldDescriptorProto.TYPE_UINT64: "uint64",
    descriptor_pb2.FieldDescriptorProto.TYPE_INT32: "int32",
    descriptor_pb2.FieldDescriptorProto.TYPE_FIXED64: "fixed64",
    descriptor_pb2.FieldDescriptorProto.TYPE_FIXED32: "fixed32",
    descriptor_pb2.FieldDescriptorProto.TYPE_BOOL: "bool",
    descriptor_pb2.FieldDescriptorProto.TYPE_STRING: "string",
    descriptor_pb2.FieldDescriptorProto.TYPE_BYTES: "bytes",
    descriptor_pb2.FieldDescriptorProto.TYPE_UINT32: "uint32",
    descriptor_pb2.FieldDescriptorProto.TYPE_SFIXED32: "sfixed32",
    descriptor_pb2.FieldDescriptorProto.TYPE_SFIXED64: "sfixed64",
    descriptor_pb2.FieldDescriptorProto.TYPE_SINT32: "sint32",
    descriptor_pb2.FieldDescriptorProto.TYPE_SINT64: "sint64",
}


def load():
    """The protos' descriptors, comments included."""
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "api.pb")
        files = sorted(os.path.join(PROTOS, f) for f in os.listdir(PROTOS) if f.endswith(".proto"))
        subprocess.run([sys.executable, "-m", "grpc_tools.protoc", f"-I{os.path.join(ROOT, 'proto')}", "--include_source_info",
                        f"--descriptor_set_out={out}", *files], check=True)
        fds = descriptor_pb2.FileDescriptorSet()
        with open(out, "rb") as f:
            fds.ParseFromString(f.read())
    return fds


def prose(text):
    """A proto comment as Markdown: lines of a paragraph joined, paragraphs kept."""
    paras = [" ".join(line.strip() for line in p.splitlines() if line.strip()) for p in re.split(r"\n\s*\n", text.strip())]
    return "\n\n".join(p for p in paras if p)


class Item:
    """A message or enum: where it is, what it says, its parts' comments."""

    def __init__(self, kind, name, desc, file, path, comments):
        self.kind, self.name, self.desc, self.file, self.path = kind, name, desc, file, path
        self.comment = comments.get(path, "")
        self.parts = [comments.get(path + (2, i), "") for i in range(len(desc.field if kind == "message" else desc.value))]


def index(fds):
    """Every message and enum by full name (".editbrain.v1.Name")."""
    items = {}
    for f in fds.file:
        comments = {}
        for loc in f.source_code_info.location:
            text = "\n\n".join(c for c in (loc.leading_comments, loc.trailing_comments) if c.strip())
            comments[tuple(loc.path)] = text

        def message(m, prefix, path):
            name = prefix + m.name
            items["." + f.package + "." + name] = Item("message", name, m, f.name, path, comments)
            for i, n in enumerate(m.nested_type):
                message(n, name + ".", path + (3, i))
            for i, e in enumerate(m.enum_type):
                enum(e, name + ".", path + (4, i))

        def enum(e, prefix, path):
            name = prefix + e.name
            items["." + f.package + "." + name] = Item("enum", name, e, f.name, path, comments)

        for i, m in enumerate(f.message_type):
            message(m, "", (4, i))
        for i, e in enumerate(f.enum_type):
            enum(e, "", (5, i))
    return items


def anchor(name):
    return name.lower().replace(".", "-")


def type_of(field, items):
    """A field's type as Markdown, linked where it is one of ours."""
    if field.type_name:
        target = items.get(field.type_name)
        if target and target.kind == "message" and target.desc.options.map_entry:
            k, v = (type_of(f, items) for f in target.desc.field)
            return f"map<{k}, {v}>"
        short = field.type_name[len(PACKAGE):] if field.type_name.startswith(PACKAGE) else field.type_name
        t = f"[`{short}`](#{anchor(short)})" if target else f"`{short}`"
    else:
        t = f"`{SCALARS[field.type]}`"
    if field.label == descriptor_pb2.FieldDescriptorProto.LABEL_REPEATED:
        return "repeated " + t
    if field.proto3_optional:
        return "optional " + t
    return t


def cell(text):
    return prose(text).replace("\n\n", "<br><br>").replace("|", "\\|") or "—"


def fields_table(item, items, skip_oneof=None):
    rows = []
    for f, c in zip(item.desc.field, item.parts):
        if skip_oneof is not None and f.HasField("oneof_index") and not f.proto3_optional and f.oneof_index == skip_oneof:
            continue
        rows.append(f"| `{f.name}` | {type_of(f, items)} | {f.number} | {cell(c)} |")
    if not rows:
        return "No fields.\n"
    return "| Field | Type | # | Meaning |\n| --- | --- | --- | --- |\n" + "\n".join(rows) + "\n"


def section(item, items, level="###", summary=""):
    """A message or enum written out in full."""
    out = [f'{level} `{item.name}` <a id="{anchor(item.name)}"></a>\n']
    if item.comment:
        out.append(prose(item.comment) + "\n")
    if summary and summary.strip() and prose(summary) not in prose(item.comment):
        out.append(f"*As a member:* {prose(summary)}\n")
    if item.kind == "enum":
        out.append("| Value | # | Meaning |\n| --- | --- | --- |")
        out += [f"| `{v.name}` | {v.number} | {cell(c)} |" for v, c in zip(item.desc.value, item.parts)]
        out.append("")
    else:
        oneofs = [o.name for o in item.desc.oneof_decl]
        out.append(fields_table(item, items))
        real = [i for i, o in enumerate(item.desc.oneof_decl) if not o.name.startswith("_")]
        for i in real:
            members = [f.name for f in item.desc.field if f.HasField("oneof_index") and f.oneof_index == i and not f.proto3_optional]
            out.append(f"One of `{oneofs[i]}`: " + ", ".join(f"`{m}`" for m in members) + ".\n")
    return "\n".join(out)


def oneof_members(item, name):
    i = next(i for i, o in enumerate(item.desc.oneof_decl) if o.name == name)
    return [(f, c) for f, c in zip(item.desc.field, item.parts) if f.HasField("oneof_index") and f.oneof_index == i]


def replies():
    """Which reply answers which query, from the engine's query function: each `Q::Name`
    arm and the first `query_reply::Kind::Reply` in it."""
    src = open(os.path.join(ROOT, "crates", "engine", "src", "controller.rs"), encoding="utf-8").read()
    found = {}
    arms = re.split(r"\n\s*Q::", src)
    for arm in arms[1:]:
        q = re.match(r"(\w+)", arm)
        r = re.search(r"query_reply::Kind::(\w+)", arm)
        if q and r and q.group(1) not in found:
            found[q.group(1)] = r.group(1)
    return found


def camel(snake):
    return "".join(p[:1].upper() + p[1:] for p in snake.split("_"))


def make():
    fds = load()
    items = index(fds)
    by = {i.name: i for i in items.values()}
    done = set()
    out = ["# The Engine API: reference", "",
           "Generated from `proto/editbrain/v1/*.proto` by `python/make_api_reference.py`: do not edit; change the protos' comments "
           "and run it. `docs/api.md` is the guide: how to talk to the engine, which connections every edit system makes, and "
           "which are optional. Times are flicks (1/705,600,000 s) unless a field says otherwise; media are named by key, "
           "`<library>#<media id>`.", ""]
    toc = ["- [The wire](#the-wire)", "- [Commands](#commands)", "- [Queries](#queries)", "- [The state stream](#the-state-stream)",
           "- [Other messages and enums](#other-messages-and-enums)", ""]
    out += toc

    def write(name, level="###", summary=""):
        if name in done or name not in by:
            return ""
        done.add(name)
        return section(by[name], items, level, summary)

    out += ["## The wire", "", "Every message either way is a 4-byte little-endian length, then that many bytes of protobuf.", ""]
    for n in ("ClientMessage", "ServerMessage"):
        out.append(write(n))

    out += ["## Commands", "", "A `Command` changes state and is answered by one `CommandReply` with its id. The commands, in the "
            "order the `kind` oneof lists them:", ""]
    command = by["Command"]
    out.append(write("Command"))
    out.append(write("CommandReply"))
    for f, c in oneof_members(command, "kind"):
        t = f.type_name[len(PACKAGE):]
        out.append(write(t, summary=c))

    out += ["## Queries", "", "A `Query` reads state and is answered by one `QueryReply` with its id, carrying the reply named "
            "under each query, or `error`.", ""]
    out.append(write("Query"))
    out.append(write("QueryReply"))
    answered = replies()
    reply_types = {camel(f.name): f.type_name[len(PACKAGE):] for f, _ in oneof_members(by["QueryReply"], "kind")}
    for f, c in oneof_members(by["Query"], "kind"):
        t = f.type_name[len(PACKAGE):]
        text = write(t, summary=c)
        reply = reply_types.get(answered.get(camel(f.name)) or answered.get(t), "")
        if text and reply:
            text += f"Answered with [`{reply}`](#{anchor(reply)}).\n"
        out.append(text)
    for f, _ in oneof_members(by["QueryReply"], "kind"):
        out.append(write(f.type_name[len(PACKAGE):]))

    out += ["## The state stream", "", "A connection whose first message is `Subscribe` receives `Event`s from then on.", ""]
    out.append(write("Subscribe"))
    out.append(write("Event"))
    for f, c in oneof_members(by["Event"], "kind"):
        out.append(write(f.type_name[len(PACKAGE):], summary=c))

    out += ["## Other messages and enums", "", "Types the messages above use, and the rest, by name.", ""]
    for name in sorted(by, key=str.lower):
        if by[name].kind == "message" and by[name].desc.options.map_entry:
            continue
        out.append(write(name))
    return "\n".join(p for p in out if p is not None).rstrip() + "\n", items


def undocumented(items):
    """Every message, field, enum and value with no comment, as "file: Name.part"."""
    missing = []
    for item in items.values():
        if item.kind == "message" and item.desc.options.map_entry:
            continue
        if not item.comment.strip():
            missing.append(f"{item.file}: {item.name}")
        parts = item.desc.field if item.kind == "message" else item.desc.value
        missing += [f"{item.file}: {item.name}.{p.name}" for p, c in zip(parts, item.parts) if not c.strip()]
    return missing


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    text, items = make()
    missing = undocumented(items)
    if a.check:
        stale = not os.path.exists(OUT) or open(OUT, encoding="utf-8").read() != text
        for m in missing:
            print(f"  undocumented: {m}")
        if stale:
            print("  docs/api-reference.md is not what the protos make: run python/make_api_reference.py")
        print(f"API reference check: {'PASS' if not missing and not stale else 'FAIL'} ({len(missing)} undocumented)")
        return 1 if missing or stale else 0
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"wrote {os.path.relpath(OUT, ROOT)}: {text.count(chr(10))} lines; {len(missing)} undocumented")
    return 0


if __name__ == "__main__":
    sys.exit(main())
