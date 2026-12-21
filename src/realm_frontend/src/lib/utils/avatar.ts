/**
 * What a member's avatar shows: the picture the realm keeps for them, or one drawn here from their principal.
 *
 * A card names a kept picture by reference (``picture:`` and a fingerprint of it, core/picture.py), so that a list of
 * users carries no picture; ``avatarSource`` reads each one once with ``user_picture``.
 */

export const PICTURE_REFERENCE = 'picture:';

/** Reads ``user``'s picture from the realm: a data URL, '' when it keeps none. */
export type PictureReader = (user: string) => Promise<string>;

// Pairs of hues, in degrees, that always go well together: the two ends of an orb's gradient.
const FAMILIES = [[265, 190], [300, 25], [220, 170], [250, 330], [160, 200], [10, 280], [200, 260], [20, 340],
	[180, 120], [285, 220]];
const ORBIT = 38; // the radius of the orbit, in a picture 100 wide
const ARC = 48; // the length of the orbit drawn
const AROUND = Math.round(2 * Math.PI * ORBIT);

/** A 32-bit hash of ``text``: FNV-1a, then mixed so that every bit depends on every character. */
function hash(text: string): number {
	let h = 0x811c9dc5;
	for (let i = 0; i < text.length; i++) {
		h = Math.imul(h ^ text.charCodeAt(i), 0x01000193);
	}
	h = Math.imul(h ^ (h >>> 16), 0x85ebca6b);
	h = Math.imul(h ^ (h >>> 13), 0xc2b2ae35);
	return (h ^ (h >>> 16)) >>> 0;
}

/** Numbers in [0, 1) drawn from ``seed`` (mulberry32): the same seed gives the same numbers everywhere. */
function numbers(seed: number): () => number {
	let a = seed;
	return () => {
		a = (a + 0x6d2b79f5) | 0;
		let t = Math.imul(a ^ (a >>> 15), 1 | a);
		t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
		return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
	};
}

/** The colour of ``hue`` (degrees), ``saturation`` and ``lightness`` (0 to 1), as #rrggbb. */
function hex(hue: number, saturation: number, lightness: number): string {
	const a = saturation * Math.min(lightness, 1 - lightness);
	const channel = (n: number) => {
		const k = (n + (((hue % 360) + 360) % 360) / 30) % 12;
		const value = lightness - a * Math.max(-1, Math.min(k - 3, 9 - k, 1));
		return Math.round(value * 255).toString(16).padStart(2, '0');
	};
	return `#${channel(0)}${channel(8)}${channel(4)}`;
}

/**
 * The picture of a member who has none: a glass orb in a gradient of one of ``FAMILIES``, with a deep light and a
 * bright one, a sheen, and an orbit with its satellite, all chosen and placed from ``seed`` (their principal). It is
 * drawn here, an SVG data URL: no other site learns whose avatar is shown.
 */
export function fallbackAvatar(seed: string): string {
	const next = numbers(hash(seed || 'anonymous'));
	const [from, to] = FAMILIES[Math.floor(next() * FAMILIES.length)];
	const shift = (next() - 0.5) * 30;
	const angle = next() * 360;
	const light = (hue: number, saturation: number, lightness: number, opacity: number) =>
		`<circle cx="${(12 + next() * 76).toFixed(1)}" cy="${(12 + next() * 76).toFixed(1)}" ` +
		`r="${(22 + next() * 10).toFixed(1)}" fill="${hex(hue, saturation, lightness)}" opacity="${opacity}"/>`;
	const orbit = angle + 200; // degrees, where the arc starts
	const end = (orbit * Math.PI) / 180 + ARC / ORBIT; // radians, where it ends and the satellite is
	const svg =
		'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><defs>' +
		`<linearGradient id="g" gradientTransform="rotate(${angle.toFixed(0)} .5 .5)">` +
		`<stop offset="0" stop-color="${hex(from + shift, 0.85, 0.5)}"/>` +
		`<stop offset="1" stop-color="${hex(to + shift, 0.9, 0.58)}"/></linearGradient>` +
		'<radialGradient id="s" cx=".3" cy=".22" r=".75"><stop offset="0" stop-color="#fff" stop-opacity=".5"/>' +
		'<stop offset=".6" stop-color="#fff" stop-opacity="0"/></radialGradient>' +
		'<filter id="soft" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="11"/></filter>' +
		'<filter id="glow" x="-2" y="-2" width="5" height="5"><feGaussianBlur stdDeviation="1.6"/></filter></defs>' +
		'<rect width="100" height="100" fill="url(#g)"/><g filter="url(#soft)">' +
		light(from + shift - 20, 0.9, 0.34, 0.75) +
		light(to + shift + 25, 1, 0.68, 0.95) +
		'</g><rect width="100" height="100" fill="url(#s)"/>' +
		`<circle cx="50" cy="50" r="${ORBIT}" fill="none" stroke="#fff" stroke-opacity=".4" stroke-width="1" ` +
		`stroke-linecap="round" stroke-dasharray="${ARC} ${AROUND - ARC}" transform="rotate(${orbit.toFixed(0)} 50 50)"/>` +
		`<g transform="translate(${(50 + ORBIT * Math.cos(end)).toFixed(1)} ${(50 + ORBIT * Math.sin(end)).toFixed(1)})">` +
		'<circle r="3.2" fill="#fff" opacity=".7" filter="url(#glow)"/><circle r="1.5" fill="#fff"/></g></svg>';
	return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}

const pictures = new Map<string, Promise<string>>();

/**
 * What to show for ``user``, whose card holds ``avatar``: their picture, read once per reference with ``readPicture``
 * (a new picture has a new reference); an avatar kept before the realm kept pictures (an address, a data URL) as it
 * is; else dicebear's for ``user``.
 */
export async function avatarSource(
	user: string,
	avatar: string | null | undefined,
	readPicture: PictureReader
): Promise<string> {
	const value = (avatar ?? '').trim();
	if (!value) return fallbackAvatar(user);
	if (!value.startsWith(PICTURE_REFERENCE)) return value;
	let picture = pictures.get(value);
	if (!picture) {
		picture = readPicture(user);
		pictures.set(value, picture);
		picture.catch(() => pictures.delete(value)); // a failed read is tried again next time
	}
	return (await picture.catch(() => '')) || fallbackAvatar(user);
}
