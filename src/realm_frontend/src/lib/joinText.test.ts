import { beforeEach, describe, expect, it, vi } from 'vitest';

const { askCanister, realms } = vi.hoisted(() => ({
	askCanister: vi.fn(),
	realms: {} as Record<string, Record<string, unknown>>
}));
vi.mock('$lib/canisters', () => ({ askCanister, createQuarterActor: async (id: string) => id }));
vi.mock('$lib/realm', () => {
	const on = (id: string) => ({ read: async (op: string) => ({ ok: true, ...(realms[id][op] as object) }) });
	return { on, read: on('here').read, must: async (reply: unknown) => await reply };
});

import { readJoinText, wordsOf } from './joinText';

const blocks = (title: string) => [
	{ kind: 'title', text: title },
	{ kind: 'box', runs: [{ text: 'I accept' }] },
	{ kind: 'button', text: 'Go on' }
];
const text = (title: string) => JSON.stringify({ success: true, version: 2, text: `# ${title}`, blocks: blocks(title) });
const NONE = JSON.stringify({ success: true, version: 0, text: '', blocks: [] });

/** The realm of the page, listed by `registries`, each with what it answers. */
function listedBy(registries: Record<string, string | Error | Promise<string>>, id = 'here') {
	realms.here = { quarter_directory: { capital: id, quarters: [{ id: 'here' }] } };
	realms[id] = { ...realms[id], realm_info: { registries: Object.keys(registries) } };
	askCanister.mockImplementation(async (registry: string) => {
		const answer = await registries[registry];
		if (answer instanceof Error) throw answer;
		return answer;
	});
}

beforeEach(() => {
	askCanister.mockReset();
	for (const id of Object.keys(realms)) delete realms[id];
});

describe('what people accept before they join', () => {
	it('is the text of the registry that lists the realm', async () => {
		listedBy({ registry: text('Before you join') });
		const read = await readJoinText();
		expect(read).toEqual({ blocks: blocks('Before you join') });
		expect(askCanister.mock.calls).toEqual([['registry', 'get_legal_text', '{"doc": "join"}']]);
		expect([wordsOf(read, 'title'), wordsOf(read, 'button'), wordsOf(null, 'title')]).toEqual(['Before you join', 'Go on', '']);
	});

	it('is nothing for a realm that no registry lists, or whose registries have no text', async () => {
		listedBy({});
		expect(await readJoinText()).toBeNull();
		listedBy({
			none: NONE,
			older: new Error("IC0536: Canister abc has no query method 'get_legal_text'"),
			gone: new Error('IC0301: Canister abc not found'),
			empty: new Error('Attempted to execute a message, but the canister contains no Wasm module')
		});
		expect(await readJoinText()).toBeNull();
	});

	it('is the first text there is', async () => {
		listedBy({ none: NONE, first: text('first'), second: text('second') });
		expect(wordsOf(await readJoinText(), 'title')).toBe('first');
	});

	it("is the capital's on a quarter, which no registry lists", async () => {
		realms.capital = {};
		listedBy({ registry: text('capital') }, 'capital');
		expect(wordsOf(await readJoinText(), 'title')).toBe('capital');
	});

	it('is an error, not nothing, when a registry fails, refuses or does not answer in time', async () => {
		listedBy({ down: new Error('fetch failed'), other: text('other') });
		await expect(readJoinText()).rejects.toThrow('fetch failed');
		listedBy({ refuses: '{"success": false, "error": "doc is one of terms, privacy"}' });
		await expect(readJoinText()).rejects.toThrow('doc is one of');
		listedBy({ slow: new Promise<string>(() => {}) });
		await expect(readJoinText(20)).rejects.toThrow('no answer in time');
	});
});
