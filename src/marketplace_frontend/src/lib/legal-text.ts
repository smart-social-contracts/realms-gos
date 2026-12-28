import { runtimeCanisterId } from './config.ts';

// The Terms of Use and the Privacy Policy. The platform's realm registry holds both, so that its operator can change
// them without a release (gos-as-a-service, docs/OPERATIONS.md), and gives each one ready to draw: none is in the code.
export type LegalDoc = 'terms' | 'privacy';
export type Run = { text: string; bold?: boolean; href?: string };
export type Block = { kind: 'title' | 'heading'; text: string } | { kind: 'text'; runs: Run[] };

const PORTALS: Record<string, string> = {
	production: 'https://gos.earth',
	staging: 'https://staging.gos.earth',
	demo: 'https://demo.gos.earth',
};

/** The same text on the environment's portal, with its earlier versions; '' where there is none. */
export const portalPage = (environment: string, doc: LegalDoc): string =>
	PORTALS[environment] ? `${PORTALS[environment]}/${doc}` : '';

async function askRegistry(args: string): Promise<string> {
	const canisterId = runtimeCanisterId('realm_registry_backend');
	if (!canisterId) throw new Error("/canister_ids.js does not name the platform's realm registry");
	const { Actor, HttpAgent } = await import('@icp-sdk/core/agent');
	const agent = new HttpAgent();
	if (/(^|\.)localhost$|^127\.0\.0\.1$/.test(window.location.hostname)) await agent.fetchRootKey();
	const registry = Actor.createActor(
		({ IDL }) => IDL.Service({ get_legal_text: IDL.Func([IDL.Text], [IDL.Text], ['query']) }),
		{ agent, canisterId }
	) as { get_legal_text: (args: string) => Promise<string> };
	return registry.get_legal_text(args);
}

/** What a registry of a release from before the texts amounts to: nobody can have set one there. */
const NONE = '{"success": true, "blocks": []}';

/** The current text, [] when none is published. Throws when the registry does not answer. */
export async function readLegalText(doc: LegalDoc, ask = askRegistry): Promise<Block[]> {
	const answer = await ask(JSON.stringify({ doc })).catch((error) => {
		if (/has no query method/.test(String(error?.message ?? error))) return NONE;
		throw error;
	});
	const reply = JSON.parse(answer);
	if (!reply.success) throw new Error(reply.error);
	return reply.blocks;
}
