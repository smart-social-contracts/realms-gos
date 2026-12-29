// The Terms of Use, the Privacy Policy and the Developer Terms. The marketplace's backend holds them, so that its operator can
// change them without a release (docs/deployment), and gives each one ready to draw: none is in the code.
export type LegalDoc = 'terms' | 'privacy' | 'developer';
export type Run = { text: string; bold?: boolean; href?: string };
export type Block = { kind: 'title' | 'heading'; text: string } | { kind: 'text' | 'box'; runs: Run[] };
/** `blocks`: [] when none is published. `name`: this version and its date, as a backend set up again counts from 1 again. */
export type LegalText = { blocks: Block[]; name: string };

/** What a backend of a release from before the texts amounts to: nobody can have set one there. */
const NONE = '{"success": true, "blocks": [], "version": 0, "versions": []}';

/** The current text; `ask` is the backend's `get_legal_text`. Throws when it does not answer, or not in time. */
export async function readLegalText(
	doc: LegalDoc,
	ask: (args: string) => Promise<string>,
	timeoutMs = 10_000
): Promise<LegalText> {
	let timer: ReturnType<typeof setTimeout> | undefined;
	const late = new Promise<never>((_, reject) => {
		timer = setTimeout(() => reject(new Error('no answer in time')), timeoutMs);
	});
	const answer = await Promise.race([ask(JSON.stringify({ doc })), late])
		.catch((error) => {
			if (/has no query method/.test(String(error?.message ?? error))) return NONE;
			throw error;
		})
		.finally(() => clearTimeout(timer));
	const reply = JSON.parse(answer);
	if (!reply.success) throw new Error(reply.error);
	return { blocks: reply.blocks, name: `${reply.version}:${reply.versions.at(-1)}` };
}

/** Each account accepts for itself: a browser may have several. */
const keyOf = (principal: string) => `developer_terms_accepted:${principal}`;

/** Whether this account accepted these Developer Terms in this browser, or there are none to accept. */
export function acceptedBefore(terms: LegalText, principal: string): boolean {
	try {
		return !terms.blocks.length || localStorage.getItem(keyOf(principal)) === terms.name;
	} catch {
		return false; // no storage: it asks each time
	}
}

export function rememberAccepted(terms: LegalText, principal: string, accepted: boolean): void {
	try {
		if (accepted) localStorage.setItem(keyOf(principal), terms.name);
		else localStorage.removeItem(keyOf(principal));
	} catch {
		// no storage: it asks again next time
	}
}
