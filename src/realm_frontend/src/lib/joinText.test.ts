import { beforeEach, describe, expect, it, vi } from 'vitest';

const { read } = vi.hoisted(() => ({ read: vi.fn() }));
vi.mock('$lib/realm', () => ({
	read,
	must: async (reply: Promise<{ ok: boolean; error?: string }>) => {
		const out = await reply;
		if (!out.ok) throw new Error(out.error);
		return out;
	}
}));

import { readJoinText, wordsOf } from './joinText';

const BLOCKS = [
	{ kind: 'title', text: 'Before you join' },
	{ kind: 'box', runs: [{ text: 'I accept' }] },
	{ kind: 'button', text: 'Go on' }
];

beforeEach(() => {
	read.mockReset();
});

describe('what people accept before they join', () => {
	it("is the realm's own text", async () => {
		read.mockResolvedValue({ ok: true, blocks: BLOCKS });
		const text = await readJoinText();
		expect(text).toEqual({ blocks: BLOCKS });
		expect(read.mock.calls).toEqual([['join_screen']]);
		expect([wordsOf(text, 'title'), wordsOf(text, 'button'), wordsOf(null, 'title')]).toEqual(['Before you join', 'Go on', '']);
	});

	it('is nothing when the realm has none', async () => {
		read.mockResolvedValue({ ok: true, blocks: [] });
		expect(await readJoinText()).toBeNull();
	});

	it('is an error, not nothing, when the realm fails, refuses or does not answer in time', async () => {
		read.mockRejectedValue(new Error('fetch failed'));
		await expect(readJoinText()).rejects.toThrow('fetch failed');
		read.mockResolvedValue({ ok: false, error: "unknown operation 'join_screen'" });
		await expect(readJoinText()).rejects.toThrow('unknown operation');
		read.mockReturnValue(new Promise(() => {}));
		await expect(readJoinText(20)).rejects.toThrow('no answer in time');
	});
});
