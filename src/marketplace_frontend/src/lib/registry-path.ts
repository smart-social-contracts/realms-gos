// The path of a file in a registry namespace, as it goes into a URL. Each segment is percent-encoded, so that a "?",
// "#" or "%" in a file's name cannot end the path or stand for another character. A path that would name another file
// once the registry or the browser reads it (an empty, "." or ".." segment, a backslash, a "%" escape such as %2e%2e,
// a "?" or "#", a control character) is refused: it gets no URL, so nothing shows or hashes such a file.

/** The URL path of ``path`` in ``namespace``, whose segments are checked the same way, or null when refused. */
export function registryUrlPath(namespace: string, path: string): string | null {
  const ns = segments(namespace);
  const file = segments(path.replace(/^\/+/, ''));
  if (!ns || !file) return null;
  return [...ns, ...file].map(encodeURIComponent).join('/');
}

/** The URL path of ``namespace`` alone (the registry lists its files there), or null when refused. */
export function registryNamespacePath(namespace: string): string | null {
  const ns = segments(namespace);
  return ns ? ns.map(encodeURIComponent).join('/') : null;
}

function segments(text: string): string[] | null {
  if (!text) return null;
  const parts = text.split('/');
  // eslint-disable-next-line no-control-regex
  const bad = (s: string) => s === '' || s === '.' || s === '..' || /[\\?#%\u0000-\u001f\u007f]/.test(s);
  return parts.some(bad) ? null : parts;
}
