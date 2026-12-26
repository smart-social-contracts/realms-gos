// The list of a package's files, realms-package.json (src/realm_backend/core/packages.py). Its own SHA-256 is the
// checksum a realm installs the package by, with the list's address, and it pins every other file.

export const PACKAGE_LIST = 'realms-package.json';

export interface PackageFile {
  path: string;
  file: Blob;
}

async function sha256(file: Blob): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', await file.arrayBuffer());
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('');
}

/** `files` with their list last; one the folder already had is written again from the files. */
export async function withPackageList(files: PackageFile[]): Promise<PackageFile[]> {
  const others = files.filter((f) => f.path !== PACKAGE_LIST);
  const listed = [];
  for (const { path, file } of others) listed.push({ path, sha256: await sha256(file), size: file.size });
  const text = JSON.stringify({ kind: 'realms-gos/package', format: 1, files: listed }, null, 1) + '\n';
  return [...others, { path: PACKAGE_LIST, file: new Blob([text], { type: 'application/json' }) }];
}
