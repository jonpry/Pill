"""Minimal reader for 64-bit SKILL context files (.cxt / .pce), following
binary/ctx.cpp's view of the layout."""
import struct

FUN, LIST, SYM, STR, FLO = 1, 2, 5, 9, 8   # cell types (ctx.cpp: 1 fun, 2 list, 9 string)


class Ctx:
    def __init__(self, path):
        d = self.d = open(path, 'rb').read()
        u16 = lambda o: struct.unpack_from('<H', d, o)[0]
        u32 = lambda o: struct.unpack_from('<I', d, o)[0]
        u64 = lambda o: struct.unpack_from('<Q', d, o)[0]
        self.u64 = u64
        hdr = u16(0x30)
        nblocks = u32(0x90)
        self.nstrings = u32(0x70)
        self.orig_strtab = u64(0x78)
        self.pages = {}            # page addr -> (file offset of block, type, cell size)
        self.funcs = []            # (cell addr, nargs, len)
        ofst = hdr
        for i in range(nblocks):
            orig = u64(0x98 + 8 * i)
            csize, ctype, bsize = u16(ofst), u16(ofst + 2), u16(ofst + 4)
            self.pages[orig & ~0xfff] = (ofst, ctype, csize)
            cnt = bsize // csize
            if ctype == FUN:
                for j in range(cnt):
                    c = ofst + 0x20 + j * csize
                    self.funcs.append((orig + 0x20 + j * csize, u16(c + 4), u16(c + 6)))
            ofst += 0x20 + cnt * csize
        self.strtab = ofst
        ofst += self.nstrings
        if u64(ofst) == 0:
            ofst += 8
        self.arytab = ofst
        # code start (word index) of every function, in cell order
        self.func_start = {}
        acc = 0
        for addr, nargs, ln in self.funcs:
            self.func_start[addr] = acc
            acc += ln
        self.ncode = acc
        self.func_of_word = []
        for addr, nargs, ln in self.funcs:
            self.func_of_word += [addr] * ln

    def word(self, i):
        return self.u64(self.arytab + 8 * i)

    def obj(self, addr):
        """(type, file offset of the object) or None."""
        addr &= ~7
        p = self.pages.get(addr & ~0xfff)
        if not p:
            return None
        return p[1], p[0] + (addr & 0xfff)

    def cstr(self, ptr):
        o = ptr - self.orig_strtab + self.strtab
        if not (self.strtab <= o < self.strtab + self.nstrings):
            return None
        return self.d[o:self.d.index(b'\0', o)].decode('latin-1')

    def sym_name(self, addr):
        o = self.obj(addr)
        if not o or o[0] != SYM:
            return None
        return self.cstr(self.u64(o[1] + 8))

    def symbols(self):
        """{name: addr} for every symbol cell."""
        out = {}
        for page, (fo, t, cs) in self.pages.items():
            if t != SYM:
                continue
            for j in range(0, 4096 - 0x20, cs):
                a = page + 0x20 + j
                n = self.sym_name(a)
                if n:
                    out.setdefault(n, a)
        return out


def show(c, addr, depth=0, maxlen=40):
    """Render a heap object as an s-expression (best effort)."""
    if addr == 0:
        return 'nil'
    tag = addr & 7
    o = c.obj(addr)
    if not o:
        return '#<0x%x>' % addr
    t, fo = o
    if t == SYM:
        return c.sym_name(addr) or '#<sym?>'
    if t == STR:
        return '"%s"' % c.cstr(c.u64(fo + 8))
    if t == FLO:
        import struct as _s
        return repr(_s.unpack_from('<d', c.d, fo + 8)[0])
    if t == FUN:
        return '#<fun 0x%x>' % (addr & ~7)
    if t == LIST:
        if depth > 12:
            return '(...)'
        items = []
        a = addr
        while a and len(items) < maxlen:
            oo = c.obj(a)
            if not oo or oo[0] != LIST:
                items.append('. ' + show(c, a, depth + 1))
                break
            items.append(show(c, c.u64(oo[1] + 8), depth + 1))
            a = c.u64(oo[1] + 16)
        return '(' + ' '.join(items) + ')'
    return '#<type%d 0x%x>' % (t, addr)


def methods(c):
    """[(generic, class, function cell addr)] from (generic class #<fun>)
    lists in the heap: the SKILL++ method table."""
    out = []
    for page, (fo, t, cs) in c.pages.items():
        if t != LIST:
            continue
        for j in range(0x20, 4096 - cs + 1, cs):
            items, a = [], page + j
            while a and len(items) < 4:
                oo = c.obj(a)
                if not oo or oo[0] != LIST:
                    break
                items.append(c.u64(oo[1] + 8))
                a = c.u64(oo[1] + 16)
            if len(items) == 3 and a == 0:
                g, k, f = items
                if c.sym_name(g) and c.sym_name(k) and c.obj(f) and c.obj(f)[0] == FUN:
                    out.append((c.sym_name(g), c.sym_name(k), f & ~7))
    return sorted(set(out))


def global_functions(c):
    """[(name, function cell addr)]: functions bound to a symbol's function
    slot (word 4 of the 56-byte symbol cell), i.e. defun/procedure."""
    funcs = {a for a, n, l in c.funcs}
    out = []
    for page, (fo, t, cs) in c.pages.items():
        if t != SYM:
            continue
        for j in range(0x20, 4096 - cs + 1, cs):
            nm = c.sym_name(page + j)
            if not nm or cs < 40:
                continue
            w = c.u64(fo + j + 32) & ~7
            if w in funcs:
                out.append((nm, w))
    return sorted(out)


def write_names(c, path):
    """Names file for daenerys -n: methods as generic__Class, globals by name."""
    with open(path, 'w') as f:
        for g, k, fn in methods(c):
            f.write('%x %s__%s\n' % (c.func_start[fn], g, k))
        for nm, fn in global_functions(c):
            f.write('%x %s\n' % (c.func_start[fn], nm))
