import { describe, expect, it, vi } from 'vitest';
import { avatarSource, fallbackAvatar } from './avatar';

const ALICE = 'x2u5m-qaaaa-aaaaa-aaaaa-aaaaa-aaaaa-aaaaa-aaaaa-aaaaa-aaaaa-lae';
const BOB = 'rrkah-fqaaa-aaaaa-aaaaq-cai';

function svgOf(url: string): string {
	expect(url.startsWith('data:image/svg+xml;utf8,')).toBe(true);
	return decodeURIComponent(url.slice('data:image/svg+xml;utf8,'.length));
}

/** The cells drawn, as "x,y" with the 1-cell margin taken off. */
function cellsOf(url: string): Set<string> {
	const cells = [...svgOf(url).matchAll(/<rect x="(\d)" y="(\d)" width="1"/g)];
	return new Set(cells.map(([, x, y]) => `${Number(x) - 1},${Number(y) - 1}`));
}

describe('fallbackAvatar', () => {
	it('draws the same pattern for the same principal and another for another', () => {
		expect(fallbackAvatar(ALICE)).toBe(fallbackAvatar(ALICE));
		expect(fallbackAvatar(ALICE)).not.toBe(fallbackAvatar(BOB));
	});

	it('is an image drawn here, which names no other site', () => {
		const svg = svgOf(fallbackAvatar(ALICE));
		expect(svg.replace('xmlns="http://www.w3.org/2000/svg"', '')).not.toMatch(/https?:|href|<image|<script/);
	});

	it('is mirrored left to right and never blank', () => {
		for (const seed of [ALICE, BOB, '', 'a', 'b', 'c']) {
			const cells = cellsOf(fallbackAvatar(seed));
			expect(cells.size).toBeGreaterThan(0);
			for (const cell of cells) {
				const [x, y] = cell.split(',').map(Number);
				expect(cells.has(`${4 - x},${y}`)).toBe(true);
			}
		}
	});
});

describe('avatarSource', () => {
	const picture = 'data:image/webp;base64,UklGRg==';

	it('draws the pattern for a member with no picture, and asks the realm nothing', async () => {
		const read = vi.fn();
		expect(await avatarSource(ALICE, '', read)).toBe(fallbackAvatar(ALICE));
		expect(await avatarSource(ALICE, undefined, read)).toBe(fallbackAvatar(ALICE));
		expect(read).not.toHaveBeenCalled();
	});

	it('shows an avatar stored before the realm kept pictures as it is', async () => {
		const read = vi.fn();
		expect(await avatarSource(ALICE, 'https://agora.example/alice.png', read)).toBe('https://agora.example/alice.png');
		expect(await avatarSource(ALICE, picture, read)).toBe(picture);
		expect(read).not.toHaveBeenCalled();
	});

	it('reads a kept picture once for each reference', async () => {
		const read = vi.fn(async () => picture);
		expect(await avatarSource(ALICE, 'picture:aaaaaaaaaaaa', read)).toBe(picture);
		expect(await avatarSource(ALICE, 'picture:aaaaaaaaaaaa', read)).toBe(picture);
		expect(read).toHaveBeenCalledTimes(1);
		expect(read).toHaveBeenCalledWith(ALICE);
		await avatarSource(ALICE, 'picture:bbbbbbbbbbbb', read);
		expect(read).toHaveBeenCalledTimes(2);
	});

	it('draws the pattern when the realm has no picture, or cannot be read, and reads again next time', async () => {
		expect(await avatarSource(BOB, 'picture:cccccccccccc', async () => '')).toBe(fallbackAvatar(BOB));
		const failing = vi.fn(async () => Promise.reject(new Error('offline')));
		expect(await avatarSource(BOB, 'picture:dddddddddddd', failing)).toBe(fallbackAvatar(BOB));
		expect(await avatarSource(BOB, 'picture:dddddddddddd', async () => picture)).toBe(picture);
	});
});
