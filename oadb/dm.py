#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""OpenAccess design-management data (data.dm) files.

An OA library keeps a data.dm at library, cell and view level
(lib/data.dm, lib/cell/data.dm, lib/cell/view/data.dm) holding properties
of that object. In a PDK the cell-level one carries the CDF (cdfData, an
AppProp of type ILList whose bytes are the SKILL list text) and cell
properties such as pdk_version.

Same container as tech.db (see db.py). Tables used:
  0x1f  string table: u32 ?, u32 bytes of strings, zero padding, strings.
        Name refs are offsets from one byte before the first string.
  0xa   properties, a column table (table.py) like tech.db's 0xb:
          class low nibble = type: 4 string, 5 app, 6 double, 9 hierarchical
          0x104 index within the type's sub-table, 0x300 name ref,
          0x301 owner row (1-based), 0x302 owner type (0 the DM object,
          1 a hierarchical property), 0x303 next sibling row (1-based),
          0x304 first top-level property row
        nested 0x30c / 0x300: string values (name refs)
        nested 0x30a / 0x300: double values (raw)
        nested 0x312: app props, 0x300 app type (name ref), 0x301 the bytes
          as a var_arrays() column
Checked against the OA API (oracle/run_dm.sh): names, order, types, string
values, app types and sizes, hierarchy.
"""

from collections import namedtuple

from .db import OADatabase
from .table import ColumnTable, var_arrays

STRING_TABLE = 0x1f
PROP_TABLE = 0xa

PROP_TYPES = {4: 'StringProp', 5: 'AppProp', 6: 'DoubleProp', 9: 'HierProp'}
OWNER_DM, OWNER_PROP = 0, 1

# value: str for StringProp, float for DoubleProp, AppValue for AppProp,
# None for HierProp; children: [Prop] (HierProp only)
Prop = namedtuple('Prop', 'name type value children')


class AppValue(namedtuple('AppValue', 'app_type data')):
    @property
    def text(self):
        """The payload as text (ILList app props hold SKILL list text)."""
        return self.data.rstrip(b'\0').decode('latin-1')


class DMData(OADatabase):
    def __init__(self, path):
        super().__init__(path)
        self._load_strings()

    def _load_strings(self):
        d = self.table(STRING_TABLE).data
        start = 8
        while start < len(d) and d[start] == 0:
            start += 1
        self._strtab, self._strbase = d, start - 1

    def name(self, ref):
        if not ref:
            return None
        o = self._strbase + ref
        return self._strtab[o:self._strtab.index(b'\0', o)].decode('latin-1')

    def props(self):
        """Top-level properties in OA order, as a tree of Prop."""
        t = ColumnTable(self.table(PROP_TABLE).data)
        c = t.count
        cls, idx = t.classes()[:c], t.array(0x104)[:c]
        names = t.array(0x300)[:c]
        owner, otype = t.array(0x301)[:c], t.array(0x302)[:c]
        nxt = t.array(0x303)[:c] if t.array(0x303) else [0] * c

        def sub(cid):
            return t.nested(cid) if cid in t.cols and t.is_nested(cid) else None

        s = sub(0x30c)
        strs = s.array(0x300) if s else []
        s = sub(0x30a)
        dbls = s.raw(0x300, 'd') if s else []
        s = sub(0x312)
        apps = []
        if s:
            types = s.array(0x300)
            blobs = var_arrays(s.cols[0x301], s.count, 'B')
            apps = [AppValue(self.name(a), bytes(b)) for a, b in zip(types, blobs)]

        def value(i):
            k = cls[i] & 0xf
            if k == 4:
                return self.name(strs[idx[i] - 1])
            if k == 5:
                return apps[idx[i] - 1]
            if k == 6:
                return dbls[idx[i] - 1]
            if k == 9:
                return None
            return ('raw', cls[i], idx[i])

        def ordered(rows):
            """Order sibling rows by their next links."""
            rows = set(rows)
            pointed = {nxt[r] - 1 for r in rows if nxt[r]}
            heads = [r for r in rows if r not in pointed]
            out = []
            r = min(heads) if heads else None
            while r is not None and r in rows and r not in out:
                out.append(r)
                r = nxt[r] - 1 if nxt[r] else None
            out += sorted(rows - set(out))     # anything not on the chain
            return out

        def build(rows):
            res = []
            for i in ordered(rows):
                kind = PROP_TYPES.get(cls[i] & 0xf, 'class%d' % cls[i])
                kids = []
                if cls[i] & 0xf == 9:
                    kids = build([j for j in range(c) if otype[j] == OWNER_PROP and owner[j] == i + 1])
                res.append(Prop(self.name(names[i]), kind, value(i), kids))
            return res

        return build([i for i in range(c) if otype[i] == OWNER_DM])

    def prop(self, name):
        """A top-level property by name, or None."""
        for p in self.props():
            if p.name == name:
                return p
        return None

    def cdf(self):
        """The CDF (cdfData) as SKILL text, or None."""
        p = self.prop('cdfData')
        return p.value.text if p and p.type == 'AppProp' else None
