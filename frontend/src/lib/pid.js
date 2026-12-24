// The person id, computed here instead of sent: 60,568 random ids were 0.4 MB
// of a 1.3 MB list (issue #186).

const BLAKE2S_IV = Uint32Array.of(
  0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19);
const BLAKE2S_SIGMA = [
  [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
  [14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3],
  [11, 8, 12, 0, 5, 2, 15, 13, 10, 14, 3, 6, 7, 1, 9, 4],
  [7, 9, 3, 1, 13, 12, 11, 14, 2, 6, 5, 10, 4, 0, 15, 8],
  [9, 0, 5, 7, 2, 4, 10, 15, 14, 1, 11, 12, 6, 8, 3, 13],
  [2, 12, 6, 10, 0, 11, 8, 3, 4, 13, 7, 5, 15, 14, 1, 9],
  [12, 5, 1, 15, 14, 13, 4, 10, 0, 7, 6, 3, 9, 2, 8, 11],
  [13, 11, 7, 14, 12, 1, 3, 9, 5, 0, 15, 4, 8, 6, 2, 10],
  [6, 15, 14, 9, 11, 3, 0, 8, 12, 2, 13, 7, 1, 4, 10, 5],
  [10, 2, 8, 4, 7, 6, 1, 5, 15, 11, 9, 14, 3, 12, 13, 0],
];
// The four working-vector cells each of a round's eight mixes touches.
const BLAKE2S_MIX = [
  [0, 4, 8, 12], [1, 5, 9, 13], [2, 6, 10, 14], [3, 7, 11, 15],
  [0, 5, 10, 15], [1, 6, 11, 12], [2, 7, 8, 13], [3, 4, 9, 14],
];

//: BLAKE2s (RFC 7693), unkeyed, as hex.
function blake2s(bytes, digestSize) {
  const h = Uint32Array.from(BLAKE2S_IV);
  h[0] ^= 0x01010000 ^ digestSize;
  const v = new Uint32Array(16);
  const m = new Uint32Array(16);
  const blocks = Math.max(1, Math.ceil(bytes.length / 64));
  for (let block = 0; block < blocks; block++) {
    const start = block * 64;
    m.fill(0);
    for (let i = start; i < Math.min(start + 64, bytes.length); i++) m[(i - start) >> 2] |= bytes[i] << (8 * (i & 3));
    v.set(h);
    v.set(BLAKE2S_IV, 8);
    const last = block === blocks - 1;
    v[12] ^= last ? bytes.length : start + 64;
    if (last) v[14] = ~v[14];
    for (const order of BLAKE2S_SIGMA) {
      for (let i = 0; i < 8; i++) {
        const [a, b, c, d] = BLAKE2S_MIX[i];
        let x;
        v[a] += v[b] + m[order[2 * i]];
        x = v[d] ^ v[a]; v[d] = (x >>> 16) | (x << 16);
        v[c] += v[d];
        x = v[b] ^ v[c]; v[b] = (x >>> 12) | (x << 20);
        v[a] += v[b] + m[order[2 * i + 1]];
        x = v[d] ^ v[a]; v[d] = (x >>> 8) | (x << 24);
        v[c] += v[d];
        x = v[b] ^ v[c]; v[b] = (x >>> 7) | (x << 25);
      }
    }
    for (let i = 0; i < 8; i++) h[i] ^= v[i] ^ v[i + 8];
  }
  let hex = "";
  for (let i = 0; i < digestSize; i++) hex += ((h[i >> 2] >>> (8 * (i & 3))) & 255).toString(16).padStart(2, "0");
  return hex;
}

const UTF8 = new TextEncoder();

//: A person's id from their natural key (`NAME|birth`), the same as
//: person_pid in scripts/person_index_files.py; tests/test_person_index_files.py
//: holds the two together.
function personPid(key) {
  return "p" + blake2s(UTF8.encode(key), 6);
}

//: The pid a `/asmuo/` segment or a `/#` hash ends in, if it is one.
function pidIn(key) {
  const m = /(?:^|-)(p[0-9a-f]{12})$/.exec(key || "");
  return m ? m[1] : null;
}

export { blake2s, personPid, pidIn };
