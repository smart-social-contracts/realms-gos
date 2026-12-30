// What people read and accept before they join: the realm's own join screen (api/join_screen.py) or, for a realm without
// one, the standard one of its marketplace. Both change without a release: none is in the code.
// @ts-expect-error canisters.js has no type declarations
import { askCanister } from '$lib/canisters';
import { must, read } from '$lib/realm';

export interface Run {
	text: string;
	bold?: boolean;
	href?: string;
}

export type Block =
	| { kind: 'title' | 'heading' | 'button'; text: string }
	| { kind: 'text' | 'box'; runs: Run[] };

export interface JoinText {
	blocks: Block[];
}

/** No marketplace is there, or one without code, or of a release from before the texts: nobody can have set one. */
const HAS_NONE =
	/IC0301|IC0536|IC0537|has no query method|contains no Wasm module|canister_not_found|valid checksum|Invalid character/;

/** The text, null when neither the realm nor its marketplace has one. Throws when either does not answer, or not in time. */
export async function readJoinText(timeoutMs = 15_000): Promise<JoinText | null> {
	let timer: ReturnType<typeof setTimeout> | undefined;
	const late = new Promise<never>((_, reject) => {
		timer = setTimeout(() => reject(new Error('no answer in time')), timeoutMs);
	});
	try {
		const blocks = await Promise.race([ownOrStandard(), late]);
		return blocks.length ? { blocks } : null;
	} finally {
		clearTimeout(timer);
	}
}

async function ownOrStandard(): Promise<Block[]> {
	const { blocks, marketplace } = await must(read('join_screen'));
	if (blocks.length || !marketplace) return blocks;
	const answer = await askCanister(marketplace, 'get_legal_text', '{"doc": "join"}').catch((e: unknown) => {
		if (HAS_NONE.test(String((e as Error)?.message ?? e))) return '{"success": true, "blocks": []}';
		throw e;
	});
	const reply = JSON.parse(answer);
	if (!reply.success) throw new Error(reply.error);
	return reply.blocks;
}

/** The words of the text's block of this kind, '' when it has none. */
export const wordsOf = (text: JoinText | null | undefined, kind: 'title' | 'button'): string =>
	(text?.blocks.find((block) => block.kind === kind) as { text: string } | undefined)?.text ?? '';
