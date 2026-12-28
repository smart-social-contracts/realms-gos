import { runtimeCanisterId } from './config.ts';

// The Terms of Use, the Privacy Policy and the Developer Terms. The platform's realm registry holds them, so that its operator
// can change them without a release (gos-as-a-service, docs/OPERATIONS.md), and gives each one ready to draw: none is in the code.
export type LegalDoc = 'terms' | 'privacy' | 'developer';
export type Run = { text: string; bold?: boolean; href?: string };
export type Block = { kind: 'title' | 'heading'; text: string } | { kind: 'text' | 'box'; runs: Run[] };
/** `blocks`: [] when none is published. `name`: this version and its date, as a registry set up again counts from 1 again. */
export type LegalText = { blocks: Block[]; name: string };

const PORTALS: Record<string, string> = {
	production: 'https://gos.earth',
	staging: 'https://staging.gos.earth',
	demo: 'https://demo.gos.earth',
};

/** The same text on the environment's portal, with its earlier versions; '' where there is none. */
export const portalPage = (environment: string, doc: LegalDoc): string =>
	doc !== 'developer' && PORTALS[environment] ? `${PORTALS[environment]}/${doc}` : '';

async function askRegistry(args: string): Promise<string> {
	const canisterId = runtimeCanisterId('realm_registry_backend');
	if (!canisterId) return NONE;
	const { Actor, HttpAgent } = await import('@icp-sdk/core/agent');
	const agent = new HttpAgent();
	if (/(^|\.)localhost$|^127\.0\.0\.1$/.test(window.location.hostname)) await agent.fetchRootKey();
	const registry = Actor.createActor(
		({ IDL }) => IDL.Service({ get_legal_text: IDL.Func([IDL.Text], [IDL.Text], ['query']) }),
		{ agent, canisterId }
	) as { get_legal_text: (args: string) => Promise<string> };
	return registry.get_legal_text(args);
}

/** What no registry, or one of a release from before the texts, amounts to: nobody can have set one there. */
const NONE = '{"success": true, "blocks": [], "version": 0, "versions": []}';

/** The current text. Throws when the registry does not answer, or not in time. */
export async function readLegalText(doc: LegalDoc, ask = askRegistry, timeoutMs = 10_000): Promise<LegalText> {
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
