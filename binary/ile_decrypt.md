# ile_decrypt.py

Recovers the key for Cadence/Ciranova `.ile` / `.cbe` SKILL blobs from the
ciphertext itself, then decrypts. Replaces the hard-coded key in Pill's
`binary/ile.cpp`.

## Scheme

`P[i] = C[i-1] ^ C[i] ^ K[(64 - i) mod 127]` for `i > 64` (first 65 bytes are a
header). The key is 127 bytes and the keystream is the previous ciphertext byte,
so each key byte recurs every 127 bytes.

## Key recovery

The plaintext is SKILL, so space, `(` and `)` dominate. For each key index, all
256 values are tried and the one whose decrypted bytes score best against a
SKILL byte-frequency table wins. A large file gives ~N/127 samples per index.

## Usage

Derive from a large file, then decrypt anything with it:

    ./ile_decrypt.py big.cbe --derive                 # prints the key
    ./ile_decrypt.py target.ile --derive-from big.cbe -o target.skill

Or let it derive from the target when the target is large enough:

    ./ile_decrypt.py big.cbe -o big.skill

`--key HEX` uses a supplied key; `--refine` rebuilds the table from the first
pass and redoes it.
