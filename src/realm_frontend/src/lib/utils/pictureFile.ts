/**
 * A member's picture from an image file they choose: the square at its centre, drawn at 256 pixels and encoded as WebP
 * (JPEG where the browser cannot write WebP), small enough for the realm to keep (core/picture.py). Drawing it again
 * leaves the file's metadata behind, a photo's location and camera among it.
 */
import { blobToDataUrl, canvasToBlob } from './imageDataUrl';

export const PICTURE_SIDE = 256;
export const PICTURE_MAX_BYTES = 40 * 1024; // core/picture.py MAX_BYTES
const QUALITIES = [0.8, 0.7, 0.6, 0.5, 0.4];

export class PictureFileError extends Error {}

/** ``file`` as a picture the realm keeps, a data URL; throws PictureFileError for a file that is no image. */
export async function pictureFromFile(file: File): Promise<string> {
	let image: ImageBitmap;
	try {
		image = await createImageBitmap(file); // turned upright as the photo's orientation says
	} catch {
		throw new PictureFileError('not an image');
	}
	const canvas = document.createElement('canvas');
	canvas.width = canvas.height = PICTURE_SIDE;
	const ctx = canvas.getContext('2d');
	if (!ctx) throw new PictureFileError('no canvas');
	const side = Math.min(image.width, image.height);
	ctx.fillStyle = '#ffffff'; // under a transparent picture: JPEG has no transparency
	ctx.fillRect(0, 0, PICTURE_SIDE, PICTURE_SIDE);
	ctx.imageSmoothingQuality = 'high';
	ctx.drawImage(image, (image.width - side) / 2, (image.height - side) / 2, side, side, 0, 0, PICTURE_SIDE, PICTURE_SIDE);
	image.close();

	for (const type of ['image/webp', 'image/jpeg']) {
		for (const quality of QUALITIES) {
			const blob = await canvasToBlob(canvas, type, quality);
			if (blob.type !== type) break; // this browser cannot write it, and gave a PNG instead
			if (blob.size <= PICTURE_MAX_BYTES) return blobToDataUrl(blob);
		}
	}
	throw new PictureFileError('too large');
}
