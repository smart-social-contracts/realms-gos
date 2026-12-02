/**
 * What a member's avatar shows: the picture the realm keeps for them, or dicebear's for a member without one.
 *
 * A card names a kept picture by reference (``picture:`` and a fingerprint of it, core/picture.py), so that a list of
 * users carries no picture; ``avatarSource`` reads each one once with ``user_picture``.
 */

export const PICTURE_REFERENCE = 'picture:';

/** Reads ``user``'s picture from the realm: a data URL, '' when it keeps none. */
export type PictureReader = (user: string) => Promise<string>;

/**
 * The picture of a member who has none: dicebear's "glass" style, seeded by their principal (the user, 2 Dec 2026:
 * "keep dicebear as default"). Showing it tells api.dicebear.com whose avatar is being looked at.
 */
export function fallbackAvatar(seed: string): string {
	return `https://api.dicebear.com/9.x/glass/svg?seed=${encodeURIComponent(seed)}`;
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
