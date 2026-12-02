import { describe, expect, it, vi } from 'vitest';
import { avatarSource, fallbackAvatar } from './avatar';

const ALICE = 'x2u5m-qaaaa-aaaaa-aaaaa-aaaaa-aaaaa-aaaaa-aaaaa-aaaaa-aaaaa-lae';
const BOB = 'rrkah-fqaaa-aaaaa-aaaaq-cai';

describe('fallbackAvatar', () => {
	it("is dicebear's glass picture, seeded by the principal, as before", () => {
		expect(fallbackAvatar(ALICE)).toBe(`https://api.dicebear.com/9.x/glass/svg?seed=${ALICE}`);
		expect(fallbackAvatar(ALICE)).not.toBe(fallbackAvatar(BOB));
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
