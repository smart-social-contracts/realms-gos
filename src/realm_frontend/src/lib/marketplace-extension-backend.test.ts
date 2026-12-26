import { describe, expect, it, vi } from 'vitest';
import { Actor, AnonymousIdentity, HttpAgent } from '@icp-sdk/core/agent';
import { Ed25519KeyIdentity } from '@icp-sdk/core/identity';

vi.mock('$lib/canisters', () => ({ backendReady: Promise.resolve(), backendStore: { subscribe: () => () => {} } }));
vi.mock('$lib/stores/auth', () => ({ principal: { subscribe: () => () => {} } }));

import { agentOfRealm } from './marketplace-extension-backend';

const idl = ({ IDL }: { IDL: any }) => IDL.Service({});

function realmActorWith(identity: Ed25519KeyIdentity | AnonymousIdentity) {
	const agent = HttpAgent.createSync({ identity, host: 'http://127.0.0.1:1', verifyQuerySignatures: false });
	return { agent, actor: Actor.createActor(idl, { agent, canisterId: 'aaaaa-aa' }) };
}

describe('the agent the marketplace adapter calls with', () => {
	it('is the realm actor’s own, the signed-in member’s', async () => {
		const { agent, actor } = realmActorWith(Ed25519KeyIdentity.generate());
		expect(await agentOfRealm(actor)).toBe(agent);
	});

	it('is refused when the realm actor is anonymous or missing, instead of calling anonymously', async () => {
		await expect(agentOfRealm(realmActorWith(new AnonymousIdentity()).actor)).rejects.toThrow(/Sign in/);
		await expect(agentOfRealm(null)).rejects.toThrow(/no agent of the realm/);
	});
});
