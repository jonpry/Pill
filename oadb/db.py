#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""Low-level reader for OpenAccess (.oa / tech.db) database files.

Observed layout (OA 22.60, little endian, 64-bit build):

  0x00  u32  magic 0x01234567
  0x04  u32  ? (1)
  0x08  u64  ? (0)
  0x10  u32  ? (0x6a)
  0x14  u32  ntables
  0x18  u64  ids[ntables]       table type ids; bit 63 marks a "named"/extension table
  ...   u64  ? (0xa0c)
  ...   u64  offsets[ntables]   absolute file offsets, ~0 means table absent
  ...   u64  sizes[ntables]
  ...
  end   u32  ? , u32 magic 0x01234567 (trailer)

The directory describes the whole file, header included: table 0x1 is the
magic, and the following small tables overlap the header region.
"""

import struct

MAGIC = 0x01234567
ABSENT = 0xFFFFFFFFFFFFFFFF


class Table:
    def __init__(self, db, index, tid, offset, size):
        self.db = db
        self.index = index
        self.id = tid
        self.offset = offset
        self.size = size

    @property
    def present(self):
        return self.offset != ABSENT

    @property
    def data(self):
        if not self.present:
            return b''
        return self.db.data[self.offset:self.offset + self.size]

    def u32(self, off):
        return struct.unpack_from('<I', self.data, off)[0]

    def u64(self, off):
        return struct.unpack_from('<Q', self.data, off)[0]

    def u32s(self, off=0, n=None):
        d = self.data
        if n is None:
            n = (len(d) - off) // 4
        return struct.unpack_from('<%dI' % n, d, off)

    def u64s(self, off=0, n=None):
        d = self.data
        if n is None:
            n = (len(d) - off) // 8
        return struct.unpack_from('<%dQ' % n, d, off)

    def __repr__(self):
        off = 'absent' if not self.present else '0x%08x' % self.offset
        return '<Table #%d id=0x%x off=%s size=0x%x>' % (self.index, self.id, off, self.size)


class OADatabase:
    def __init__(self, path):
        self.path = path
        with open(path, 'rb') as f:
            self.data = f.read()
        self._parse_header()

    def _parse_header(self):
        d = self.data
        magic, self.hdr_a, self.hdr_b, self.hdr_c, n = struct.unpack_from('<IIQII', d, 0)
        if magic != MAGIC:
            raise ValueError('%s: bad magic 0x%08x' % (self.path, magic))
        tail_magic = struct.unpack_from('<I', d, len(d) - 4)[0]
        if tail_magic != MAGIC:
            raise ValueError('%s: bad trailer magic 0x%08x' % (self.path, tail_magic))

        base = 0x18
        ids = struct.unpack_from('<%dQ' % n, d, base)
        base += 8 * n
        # unknown u64 between ids and offsets (0xa0c here, which equals the size
        # of the unclaimed gap that follows the table at offset 0x3026c)
        self.hdr_extra = struct.unpack_from('<Q', d, base)[0]
        base += 8
        offs = struct.unpack_from('<%dQ' % n, d, base)
        sizes = struct.unpack_from('<%dQ' % n, d, base + 8 * n)
        self.data_start = base + 16 * n

        self.tables = [Table(self, i, t, o, s) for i, (t, o, s) in enumerate(zip(ids, offs, sizes))]
        self.by_id = {t.id: t for t in self.tables}

        for t in self.tables:
            if t.present and t.offset + t.size > len(d):
                raise ValueError('%r runs past end of file' % t)

    def table(self, tid):
        return self.by_id[tid]

    def version_strings(self):
        """Printable strings near the start of the file (build/version info)."""
        out = []
        cur = b''
        for b in self.data[:0x2000]:
            if 0x20 <= b < 0x7f:
                cur += bytes([b])
            else:
                if len(cur) >= 6:
                    out.append(cur.decode())
                cur = b''
        return out
