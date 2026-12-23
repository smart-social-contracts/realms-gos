// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { fileToCompressedDataUrl } from './imageDataUrl';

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
