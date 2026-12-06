#!/usr/bin/env python3
"""Make crates/interchange/src/aaf/metadict.bin: the MetaDictionary every AAF file carries.

An AAF file describes its own data model: every class and type it may use, under
/MetaDictionary-1. It's the same in every file editbrain writes, so it is made once, here,
from an empty file written by pyaaf2 (MIT, github.com/markreidvfx/pyaaf2) and kept as data.
Run it with pyaaf2 installed (a scratch venv: `uv pip install pyaaf2==1.7.1`); it isn't
needed to build or run editbrain.

The format: for each storage or stream under /MetaDictionary-1, in depth-first order,
  u16 path length, the path (UTF-8, from below /MetaDictionary-1, "" for itself),
  u8 kind (0 storage, 1 stream),
  a storage's 16-byte CLSID, or a stream's u32 length and its bytes.

Its weak references point through the file's "referenced properties" table; the
MetaDictionary's use entries 0 (its ClassDefinitions) and 1 (its TypeDefinitions) only,
which this checks, so a writer puts those two first.
"""
import os
import struct
import tempfile
import sys

import aaf2
from aaf2.cfb import CompoundFileBinary

out = sys.argv[1] if len(sys.argv) > 1 else "crates/interchange/src/aaf/metadict.bin"

tmp = tempfile.mkdtemp()
empty = os.path.join(tmp, "empty.aaf")
with aaf2.open(empty, "w", extensions=False) as f:
    pass
cfb = CompoundFileBinary(open(empty, "rb"), "rb")

top = {e.name: e for e in cfb.find("/").listdir()}
table = top["referenced properties"].open().read()
paths, path = [], []
for (pid,) in struct.iter_unpack("<H", table[7:]):
    if pid:
        path.append(pid)
    else:
        paths.append(path)
        path = []
assert paths[:2] == [[1, 3], [1, 4]], paths

used = set()


def check(data, name):
    """The weak reference table indexes a properties stream or an index stream uses."""
    if name == "properties":
        _, _, n = struct.unpack_from("<BBH", data, 0)
        heads = [struct.unpack_from("<HHH", data, 4 + 6 * i) for i in range(n)]
        at = 4 + 6 * n
        for pid, fmt, size in heads:
            if fmt == 0x02:  # a weak reference
                used.add(struct.unpack_from("<H", data, at)[0])
            at += size
    elif name.endswith(" index"):
        pass  # strong sets and vectors; weak reference arrays are checked below


root = top["MetaDictionary-1"]
entries = []


def walk(e, rel):
    if e.isdir():
        entries.append((rel, 0, bytes(e.class_id.bytes_le)))
        for ch in sorted(e.listdir(), key=lambda c: c.name):
            walk(ch, (rel + "/" if rel else "") + ch.name)
    else:
        data = e.open().read()
        check(data, e.name)
        if e.name.endswith(" index") and len(data) >= 11 and not (e.name.startswith("ClassDefinitions") or e.name.startswith("TypeDefinitions") or e.name.startswith("Properties")):
            # A weak reference array's index: count, then its table index.
            used.add(struct.unpack_from("<H", data, 4)[0])
        entries.append((rel, 1, data))


walk(root, "")
assert used <= {0, 1}, used

with open(out, "wb") as o:
    for rel, kind, data in entries:
        p = rel.encode("utf-8")
        o.write(struct.pack("<H", len(p)) + p + bytes([kind]))
        if kind == 0:
            o.write(data)
        else:
            o.write(struct.pack("<I", len(data)) + data)
print(f"{out}: {len(entries)} entries, weak reference indexes used {sorted(used)}")
os.remove(empty)
os.rmdir(tmp)
