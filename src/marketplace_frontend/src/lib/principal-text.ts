// A canister id the marketplace puts in a URL comes from a listing or the configuration: only a principal in its one
// textual form passes (lowercase base32 groups of five over a CRC32 of the bytes and the bytes, at most 29). No canister
// import, so the unit tests run it; the backend checks the same (api/config.py, is_principal_text).

const ALPHABET = 'abcdefghijklmnopqrstuvwxyz234567';

function crc32(bytes: Uint8Array): number {
  let crc = 0xffffffff;
  for (const byte of bytes) {
    crc ^= byte;
    for (let k = 0; k < 8; k++) crc = (crc >>> 1) ^ (0xedb88320 & -(crc & 1));
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function base32Decode(text: string): Uint8Array | null {
  let bits = 0;
  let value = 0;
  const out: number[] = [];
  for (const ch of text) {
    const index = ALPHABET.indexOf(ch);
    if (index < 0) return null;
    value = (value << 5) | index;
    bits += 5;
    if (bits >= 8) {
      out.push((value >>> (bits - 8)) & 0xff);
      bits -= 8;
    }
  }
  if (bits >= 5 || (value & ((1 << bits) - 1)) !== 0) return null; // leftover bits must be zero padding
  return Uint8Array.from(out);
}

function base32Encode(bytes: Uint8Array): string {
  let bits = 0;
  let value = 0;
  let out = '';
  for (const byte of bytes) {
    value = (value << 8) | byte;
    bits += 8;
    while (bits >= 5) {
      out += ALPHABET[(value >>> (bits - 5)) & 31];
      bits -= 5;
    }
  }
  if (bits > 0) out += ALPHABET[(value << (5 - bits)) & 31];
  return out;
}

/** Whether `text` is a principal in its textual form. */
export function isPrincipalText(text: unknown): boolean {
  if (typeof text !== 'string' || !text || text.length > 63) return false;
  const data = base32Decode(text.replace(/-/g, ''));
  if (!data || data.length < 4 || data.length > 33) return false;
  const body = data.slice(4);
  const checksum = ((data[0] << 24) | (data[1] << 16) | (data[2] << 8) | data[3]) >>> 0;
  if (crc32(body) !== checksum) return false;
  const canonical = base32Encode(data).match(/.{1,5}/g)!.join('-');
  return canonical === text;
}
