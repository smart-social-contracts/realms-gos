// What people read and accept before they join. The realm registry that lists the realm holds the text (its
// get_legal_text), so that the platform can change it without a release: none is in the code.
// @ts-expect-error canisters.js has no type declarations
import { askCanister, createQuarterActor } from '$lib/canisters';
import { must, on, read } from '$lib/realm';
import { quarterFederation } from '$lib/stores/quarters';

export interface Run {
	text: string;
	bold?: boolean;
	href?: string;
}

export type Block =
	| { kind: 'title' | 'heading' | 'button'; text: string }
	| { kind: 'text' | 'box'; runs: Run[] };

export interface JoinText {
	/** The whole text, whose SHA-256 the realm keeps of a member who accepted it. */
	text: string;
	/** The same text, ready to draw. */
	blocks: Block[];
}

/** A registry that is gone, has no code, or is of a release from before the texts: nobody can have set one there. */
const HAS_NONE = /IC0301|IC0536|IC0537|has no query method|contains no Wasm module/;

/** The text of the first registry that has one, null when none has. Throws when a registry does not answer. */
export async function readJoinText(timeoutMs = 15_000): Promise<JoinText | null> {
	let timer: ReturnType<typeof setTimeout> | undefined;
	const late = new Promise<never>((_, reject) => {
		timer = setTimeout(() => reject(new Error('no answer in time')), timeoutMs);
	});
	try {
		return await Promise.race([fromRegistries(), late]);
	} finally {
		clearTimeout(timer);
	}
}

async function fromRegistries(): Promise<JoinText | null> {
	// A quarter is listed through its capital.
	const { isQuarter, parentRealmCanisterId } = quarterFederation(await must(read('quarter_directory')) as never);
	const listed = isQuarter ? on(await createQuarterActor(parentRealmCanisterId)) : { read };
	const { registries = [] } = await must(listed.read('realm_info'));
	for (const registry of registries) {
		try {
			const reply = JSON.parse(await askCanister(registry, 'get_legal_text', '{"doc": "join"}'));
			if (!reply.success) throw new Error(reply.error);
			if (reply.version) return { text: reply.text, blocks: reply.blocks };
		} catch (e) {
			if (!HAS_NONE.test(String((e as Error)?.message ?? e))) throw e;
		}
	}
	return null;
}

/** The words of the text's block of this kind, '' when it has none. */
export const wordsOf = (text: JoinText | null | undefined, kind: 'title' | 'button'): string =>
	(text?.blocks.find((block) => block.kind === kind) as { text: string } | undefined)?.text ?? '';
