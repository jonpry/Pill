#!/usr/bin/env python3
"""Decrypt Ciranova/Cadence .ile/.cbe SKILL blobs without a hard-coded key.

The scheme is a CBC-like XOR stream:

    P[i] = C[i-1] ^ C[i] ^ K[(64 - i) mod 127]      for i > 64

so the same key byte is reused every 127 bytes and the keystream is the
previous ciphertext byte.  The first 65 bytes are a header.

Because the plaintext is SKILL (Lisp), space, '(' and ')' dominate, so each key
byte can be recovered independently: for every key index, try all 256 values
and keep the one whose decrypted bytes score best against a SKILL byte
frequency table.  A large file gives ~N/127 samples per index.

Usage:
    ile_decrypt.py FILE [-o OUT] [--key HEX] [--refine]
"""
import sys, argparse

KEYLEN = 127
START = 64
HEADER = 65

# SKILL byte-likelihood table (0..255, higher = more likely), derived from a
# decrypted PDK file.  Space, '(' and ')' are the strongest signals.
W = bytes.fromhex("0000000000000000000001000000000000000000000000000000000000000000ff004d00000100006a6a000001030101120d07000000000000000100000101000003041f2213171d042700010a19250d1600072609020c020f00000004000072006f074644c03a35185200066f235741253046449a38260502090100000001000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000")


def derive(data, weights=W):
    samples = [[] for _ in range(KEYLEN)]
    for i in range(HEADER, len(data)):
        samples[(START - i) % KEYLEN].append(data[i - 1] ^ data[i])
    key = [0] * KEYLEN
    for ki in range(KEYLEN):
        best = (-1, 0)
        for k in range(256):
            s = 0
            for d in samples[ki]:
                s += weights[d ^ k]
            if s > best[0]:
                best = (s, k)
        key[ki] = best[1]
    return bytes(key)


def decrypt(data, key):
    out = bytearray()
    ki = START
    vstate = 0
    for i, b in enumerate(data):
        if i > HEADER - 1:
            out.append(vstate ^ b ^ key[ki])
        vstate = b
        ki -= 1
        if ki < 0:
            ki = KEYLEN - 1
    return bytes(out)


def score(pt):
    if not pt:
        return 0.0
    printable = sum(1 for b in pt if b in (9, 10, 13) or 32 <= b < 127)
    opens = pt.count(0x28)
    closes = pt.count(0x29)
    bal = 1.0 - abs(opens - closes) / max(1, opens + closes)
    return printable / len(pt) + bal


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("-o", "--out")
    ap.add_argument("--key", help="use this hex key instead of deriving")
    ap.add_argument("--refine", action="store_true",
                    help="rebuild the frequency table from the first pass and redo")
    ap.add_argument("--derive-from", metavar="BIGFILE",
                    help="derive the key from a large file instead of the target")
    ap.add_argument("--derive", action="store_true",
                    help="print the derived key and exit")
    a = ap.parse_args()

    data = open(a.file, "rb").read()
    if a.derive:
        src = open(a.derive_from or a.file, "rb").read()
        print(derive(src).hex())
        return
    if a.key:
        key = bytes.fromhex(a.key)
    elif a.derive_from:
        src = open(a.derive_from, "rb").read()
        key = derive(src)
        sys.stderr.write("derived key %s (from %s)\n" % (key.hex(), a.derive_from))
    else:
        key = derive(data)
        pt = decrypt(data, key)
        if a.refine:
            from collections import Counter
            c = Counter(pt)
            mx = max(c.values()) if c else 1
            w = bytes(min(255, round(255 * c.get(b, 0) / mx)) for b in range(256))
            key = derive(data, w)
            pt = decrypt(data, key)
        s = score(pt)
        sys.stderr.write("derived key %s  score %.3f\n" % (key.hex(), s))
        if s < 1.5:
            sys.stderr.write("warning: low score, output may be wrong\n")
    pt = decrypt(data, key)
    if a.out:
        open(a.out, "wb").write(pt)
    else:
        sys.stdout.buffer.write(pt)


if __name__ == "__main__":
    main()
