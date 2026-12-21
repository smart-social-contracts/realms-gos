import { describe, expect, it, vi } from 'vitest';
import { avatarSource, fallbackAvatar } from './avatar';

const ALICE = 'x2u5m-qaaaa-aaaaa-aaaaa-aaaaa-aaaaa-aaaaa-aaaaa-aaaaa-aaaaa-lae';
const BOB = 'rrkah-fqaaa-aaaaa-aaaaq-cai';

const PREFIX = 'data:image/svg+xml;utf8,';

function svgOf(url: string): string {
	expect(url.startsWith(PREFIX)).toBe(true);
	return decodeURIComponent(url.slice(PREFIX.length));
}

describe('fallbackAvatar', () => {
	it('draws the same orb for the same principal and another for another', () => {
		expect(fallbackAvatar(ALICE)).toBe(fallbackAvatar(ALICE));
		expect(fallbackAvatar(ALICE)).not.toBe(fallbackAvatar(BOB));
	});

	it('is drawn here: an SVG that names no other site and runs nothing', () => {
		for (const seed of [ALICE, BOB, '']) {
			const svg = svgOf(fallbackAvatar(seed)).replace('xmlns="http://www.w3.org/2000/svg"', '');
			expect(svg).not.toMatch(/https?:|href|<image|<script|<foreignObject|\son[a-z]+=/i);
			for (const colour of svg.match(/(?:stop-color|fill)="#[^"]*"/g) ?? []) {
				expect(colour).toMatch(/="#(?:[0-9a-f]{3}|[0-9a-f]{6})"$/);
			}
		}
	});

	it('puts the satellite at the end of the orbit', () => {
		for (const seed of [ALICE, BOB, 'a', 'b', 'c']) {
			const svg = svgOf(fallbackAvatar(seed));
			const [, x, y] = svg.match(/translate\(([\d.-]+) ([\d.-]+)\)/)!.map(Number);
			expect(Math.hypot(x - 50, y - 50)).toBeCloseTo(38, 0);
		}
	});
});

describe('avatarSource', () => {
	const picture = 'data:image/webp;base64,UklGRg==';

	it('shows the default for a member with no picture, and asks the realm nothing', async () => {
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

	it('shows the default when the realm has no picture, or cannot be read, and reads again next time', async () => {
		expect(await avatarSource(BOB, 'picture:cccccccccccc', async () => '')).toBe(fallbackAvatar(BOB));
		const failing = vi.fn(async () => Promise.reject(new Error('offline')));
		expect(await avatarSource(BOB, 'picture:dddddddddddd', failing)).toBe(fallbackAvatar(BOB));
		expect(await avatarSource(BOB, 'picture:dddddddddddd', async () => picture)).toBe(picture);
	});
});
