import { beforeEach, describe, expect, it, vi } from 'vitest';

const { read, askCanister } = vi.hoisted(() => ({ read: vi.fn(), askCanister: vi.fn() }));
vi.mock('$lib/canisters', () => ({ askCanister }));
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
	askCanister.mockReset();
});

describe('what people accept before they join', () => {
	it("is the realm's own text", async () => {
		read.mockResolvedValue({ ok: true, blocks: BLOCKS });
		const text = await readJoinText();
		expect(text).toEqual({ blocks: BLOCKS });
		expect(read.mock.calls).toEqual([['join_screen']]);
		expect(askCanister).not.toHaveBeenCalled();
		expect([wordsOf(text, 'title'), wordsOf(text, 'button'), wordsOf(null, 'title')]).toEqual(['Before you join', 'Go on', '']);
	});

	it("is the marketplace's when the realm has none", async () => {
		read.mockResolvedValue({ ok: true, blocks: [], marketplace: 'market' });
		askCanister.mockResolvedValue(JSON.stringify({ success: true, blocks: BLOCKS }));
		expect(await readJoinText()).toEqual({ blocks: BLOCKS });
		expect(askCanister.mock.calls).toEqual([['market', 'get_legal_text', '{"doc": "join"}']]);
	});

	it('is nothing when neither has one', async () => {
		read.mockResolvedValue({ ok: true, blocks: [], marketplace: '' });
		expect(await readJoinText()).toBeNull();
		expect(askCanister).not.toHaveBeenCalled();
		read.mockResolvedValue({ ok: true, blocks: [], marketplace: 'market' });
		askCanister.mockResolvedValue('{"success": true, "blocks": []}');
		expect(await readJoinText()).toBeNull();
		for (const none of [
			"Canister abc has no query method 'get_legal_text'",
			'IC0301: Canister abc not found',
			'HTTP request failed: 400 Bad Request, error: canister_not_found',
			'Principal "not-an-id" does not have a valid checksum',
			'Invalid character: " "'
		]) {
			askCanister.mockRejectedValue(new Error(none));
			expect(await readJoinText()).toBeNull();
		}
	});

	it('is an error, not nothing, when the marketplace fails, refuses or does not answer in time', async () => {
		read.mockResolvedValue({ ok: true, blocks: [], marketplace: 'market' });
		askCanister.mockRejectedValue(new Error('fetch failed'));
		await expect(readJoinText()).rejects.toThrow('fetch failed');
		askCanister.mockResolvedValue('{"success": false, "error": "doc is one of terms"}');
		await expect(readJoinText()).rejects.toThrow('doc is one of');
		askCanister.mockReturnValue(new Promise(() => {}));
		await expect(readJoinText(20)).rejects.toThrow('no answer in time');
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
