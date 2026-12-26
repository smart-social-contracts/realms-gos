// The package digest a reviewer approves: what a realm's install computes over the files it takes from a package
// (docs/architecture/trust-and-registry.md, "The package digest"), computed here over the bytes the reviewer's browser
// fetched from the marketplace's file registry. tests/fixtures/package-digest-vectors.json holds the digests of four
// packages, which the realm, the CLI, the file registry and this module all compute. No canister import.

export const DIGEST_HEADER = 'realms-gos/package-digest 1\n';

export type PackageKind = 'ext' | 'codex' | 'assistant';

/** Where the registry holds a listing's package: a realm installs extensions and codices from ext/<id>/<version>. */
export function packageNamespace(kind: PackageKind, id: string, version: string): string {
  return `${kind === 'assistant' ? 'assistant' : 'ext'}/${id}/${version}`;
}

/**
 * Where a listing's screenshots are: in its own package, at the namespace of the version on offer, among the files a
 * review vouches for. Not in the namespace the listing names, which is free text and can be another listing's. Returns
 * that namespace and the paths of its comma-separated ``screenshots``, or none without an id and a version.
 */
export function screenshotFiles(
  kind: PackageKind,
  item: { extension_id?: string; codex_id?: string; assistant_id?: string; version?: string; screenshots?: string },
): { namespace: string; paths: string[] } {
  const id = item.extension_id ?? item.codex_id ?? item.assistant_id ?? '';
  if (!id || !item.version) return { namespace: '', paths: [] };
  const paths = (item.screenshots ?? '').split(',').map((p) => p.trim()).filter(Boolean);
  return { namespace: packageNamespace(kind, id, item.version), paths };
}

/** What a reviewer reads of a file: its text, or, for bytes that are not UTF-8, that it is binary and how it starts. */
export type FileContent = { text: string } | { binary: true; head: string };

/**
 * ``data`` as the review panel shows it: decoded from the very bytes that were hashed, not fetched again, so that what
 * the reviewer reads is what the approval's digest names. Bytes that are not valid UTF-8 are shown as binary, with
 * the hex of their first 32 bytes.
 */
export function fileContent(data: Uint8Array): FileContent {
  try {
    return { text: new TextDecoder('utf-8', { fatal: true }).decode(data) };
  } catch {
    return { binary: true, head: [...data.subarray(0, 32)].map((b) => b.toString(16).padStart(2, '0')).join(' ') };
  }
}

/** Whether a realm's install takes the file at `path` of a package whose manifest is `manifest`. */
export function taken(path: string, manifest: Record<string, unknown>): boolean {
  if (path === 'manifest.json') return true;
  if (manifest.kind === 'codex') return path === 'backend/hooks.py';
  return path.startsWith('frontend/') || (path === 'backend/entry.py' && Boolean(manifest.backend));
}

const encoder = new TextEncoder();

/** Whether code unit `i` of `text` is a surrogate without its pair: no text, and no UTF-8 bytes to hash. */
function loneSurrogate(text: string, i: number): boolean {
  const unit = text.charCodeAt(i);
  if (unit >= 0xd800 && unit <= 0xdbff) {
    const next = text.charCodeAt(i + 1);
    return !(next >= 0xdc00 && next <= 0xdfff);
  }
  if (unit >= 0xdc00 && unit <= 0xdfff) {
    const prev = text.charCodeAt(i - 1);
    return !(prev >= 0xd800 && prev <= 0xdbff);
  }
  return false;
}

/**
 * Why a realm does not take `path` as a file of a package, or null (src/realm_backend/api/extensions.py,
 * package_path). The paths it takes have no control character, no lone surrogate (which has no UTF-8 bytes to hash)
 * and no empty, "." or ".." part, so each line of the digest's text, a path, a tab and a hash, is one file of the
 * package, named in one way only.
 */
export function pathProblem(path: string): string | null {
  if (typeof path !== 'string' || path === '') return 'an empty path';
  for (let i = 0; i < path.length; i++) {
    const unit = path.charCodeAt(i);
    if (unit < 0x20 || (unit >= 0x7f && unit <= 0x9f)) return 'a control character';
    if (loneSurrogate(path, i)) return 'a lone surrogate';
  }
  const parts = path.split('/');
  if (parts.includes('')) return 'an empty part, or a leading or trailing slash';
  if (parts.includes('.') || parts.includes('..')) return "a '.' or '..' part";
  return null;
}

// Characters that show as nothing, or turn the text around them: control characters, the marks and embeddings of
// right-to-left text, and the zero-width ones.
const HIDDEN = new Set([0x061c, 0x00ad, 0x200b, 0x200c, 0x200d, 0x200e, 0x200f, 0x202a, 0x202b, 0x202c, 0x202d,
  0x202e, 0x2060, 0x2066, 0x2067, 0x2068, 0x2069, 0xfeff]);

/** `path` as a reviewer must see it: each character that would show as nothing, or reorder what follows, written as
 * \u{...}, and so is a lone surrogate. Everything else is as it is. */
export function visiblePath(path: string): string {
  let out = '';
  for (let i = 0; i < path.length; i++) {
    const unit = path.charCodeAt(i);
    if (unit < 0x20 || (unit >= 0x7f && unit <= 0x9f) || HIDDEN.has(unit) || loneSurrogate(path, i)) {
      out += `\\u{${unit.toString(16).toUpperCase().padStart(4, '0')}}`;
    } else {
      out += path[i];
    }
  }
  return out;
}

/** Order two paths as their UTF-8 bytes order them (JavaScript's own < orders UTF-16 code units). */
export function byUtf8(a: string, b: string): number {
  const x = encoder.encode(a);
  const y = encoder.encode(b);
  for (let i = 0; i < Math.min(x.length, y.length); i++) {
    if (x[i] !== y[i]) return x[i] - y[i];
  }
  return x.length - y.length;
}

export async function sha256Hex(data: Uint8Array): Promise<string> {
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', data));
  return Array.from(hash, (b) => b.toString(16).padStart(2, '0')).join('');
}

export interface PackageFile {
  path: string;
  size: number;
  sha256: string;
}

/** The files a realm takes of `files` (path → bytes), with their hashes, in digest order, and the package digest. */
export async function packageDigest(
  files: Map<string, Uint8Array>,
): Promise<{ digest: string; files: PackageFile[] }> {
  const manifestBytes = files.get('manifest.json');
  if (!manifestBytes) throw new Error('the package holds no manifest.json');
  const manifest = JSON.parse(new TextDecoder().decode(manifestBytes));
  if (!manifest || typeof manifest !== 'object' || Array.isArray(manifest)) {
    throw new Error('the package manifest.json is not a record');
  }
  const paths = [...files.keys()].filter((p) => taken(p, manifest)).sort(byUtf8);
  for (const path of paths) {
    const problem = pathProblem(path);
    if (problem) {
      throw new Error(
        `the file ${visiblePath(path)} has ${problem} in its path, which a realm does not take: `
          + 'this version cannot be approved',
      );
    }
  }
  const listed: PackageFile[] = [];
  for (const path of paths) {
    const data = files.get(path)!;
    listed.push({ path, size: data.length, sha256: await sha256Hex(data) });
  }
  const text = DIGEST_HEADER + listed.map((f) => `${f.path}\t${f.sha256}\n`).join('');
  return { digest: `sha256:${await sha256Hex(encoder.encode(text))}`, files: listed };
}
