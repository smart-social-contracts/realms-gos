// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { fileToCompressedDataUrl, svgToRasterDataUrl } from './imageDataUrl';

describe('fileToCompressedDataUrl', () => {
	afterEach(() => {
		vi.unstubAllGlobals();
		vi.restoreAllMocks();
	});

	it('loads an image it must shrink from a data: URL, which the realm CSP allows (blob: it refuses)', async () => {
		const sources: string[] = [];
		vi.stubGlobal(
			'Image',
			class {
				onload: (() => void) | null = null;
				onerror: (() => void) | null = null;
				width = 2000;
				height = 1000;
				set src(value: string) {
					sources.push(value);
					queueMicrotask(() => this.onload?.());
				}
			}
		);
		const objectUrl = vi.fn(() => 'blob:refused-by-csp');
		vi.stubGlobal('URL', Object.assign(Object.create(URL), { createObjectURL: objectUrl, revokeObjectURL: vi.fn() }));
		// jsdom has no canvas: the shrinking stops there, after the image loaded.
		vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null);

		const gif = new File([new Uint8Array([0x47, 0x49, 0x46, 0x38, 0x39, 0x61])], 'logo.gif', { type: 'image/gif' });
		await expect(fileToCompressedDataUrl(gif)).rejects.toThrow('Canvas not supported');

		expect(objectUrl).not.toHaveBeenCalled();
		expect(sources).toEqual(['data:image/gif;base64,R0lGODlh']);
	});
});

describe('svgToRasterDataUrl', () => {
	afterEach(() => {
		vi.unstubAllGlobals();
		vi.restoreAllMocks();
	});

	/** A canvas that records what is drawn and encodes to blobs of `sizes[type]` bytes. */
	function fakeCanvas(sizes: Record<string, number>) {
		const drawn: Array<{ src: string; width: number; height: number }> = [];
		const filled: string[] = [];
		vi.stubGlobal(
			'Image',
			class {
				onload: (() => void) | null = null;
				#src = '';
				get src() {
					return this.#src;
				}
				set src(value: string) {
					this.#src = value;
					queueMicrotask(() => this.onload?.());
				}
			}
		);
		vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(function (this: HTMLCanvasElement) {
			const canvas = this;
			return {
				drawImage: (img: { src?: string }, _x: number, _y: number, width: number, height: number) =>
					drawn.push({ src: String(img.src ?? 'canvas'), width, height }),
				clearRect: () => {},
				fillRect: () => filled.push(`${canvas.width}x${canvas.height}`),
				fillStyle: '',
				globalCompositeOperation: ''
			} as unknown as CanvasRenderingContext2D;
		});
		vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation((done: BlobCallback, type?: string) =>
			done(new Blob([new Uint8Array(sizes[type ?? 'image/png'] ?? 1)], { type }))
		);
		return { drawn, filled };
	}

	const SVG = 'data:image/svg+xml;base64,PHN2Zy8+';

	it('draws a generated SVG at the size asked and gives a PNG', async () => {
		const { drawn } = fakeCanvas({ 'image/png': 2048 });
		const url = await svgToRasterDataUrl(SVG, { width: 512, height: 512 });
		expect(url.startsWith('data:image/png;base64,')).toBe(true);
		expect(drawn).toEqual([{ src: SVG, width: 512, height: 512 }]);
	});

	it('gives a JPEG on white when the PNG would be too large', async () => {
		const { filled } = fakeCanvas({ 'image/png': 800 * 1024, 'image/jpeg': 100 * 1024 });
		const url = await svgToRasterDataUrl(SVG, { width: 1600, height: 900 });
		expect(url.startsWith('data:image/jpeg;base64,')).toBe(true);
		expect(filled).toEqual(['1600x900']);
	});
});
