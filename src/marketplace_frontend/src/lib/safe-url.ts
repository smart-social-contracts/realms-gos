// URLs the marketplace sends a browser to, or puts in a link, that come from somewhere else: a billing service's reply,
// a listing's fields. Only https:// passes; anything else (javascript:, data:, http:, a bare host) is "".

/** `value` when it is an absolute https URL, else "". */
export function httpsUrl(value: unknown): string {
  if (typeof value !== 'string') return '';
  const text = value.trim();
  try {
    const url = new URL(text);
    return url.protocol === 'https:' && url.hostname ? text : '';
  } catch {
    return '';
  }
}
