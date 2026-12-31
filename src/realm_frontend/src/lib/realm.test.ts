import { describe, expect, it, vi } from 'vitest';
import { IDL } from '@icp-sdk/core/candid';

const poll = vi.fn();
vi.mock('$lib/canisters', () => ({ backend: {}, quarterBackend: {} }));
vi.mock('@icp-sdk/core/agent', async (importOriginal) => ({
	...(await importOriginal<typeof import('@icp-sdk/core/agent')>()),
	Actor: { agentOf: () => 'agent', canisterIdOf: () => 'realm-id' },
	pollForResponse: (...args: unknown[]) => poll(...args)
}));

import { get } from 'svelte/store';
import { RejectError, UncertifiedRejectUpdateErrorCode, UnexpectedV4StatusErrorCode, UnknownError } from '@icp-sdk/core/agent';
import { Principal } from '@icp-sdk/core/principal';
import { sentForApproval } from '$lib/stores/approvalSent';
import { on, stillProcessing } from './realm';

const REQUEST_ID = new Uint8Array([7, 7, 7]);

/** What @icp-sdk/core 6.1 throws when a v4 call's certificate says `status` (HttpAgent.call, the default case). */
function v4(status: string) {
	const code = new UnexpectedV4StatusErrorCode(status, REQUEST_ID as never, { status: 200 } as never, new Uint8Array());
	const realm = Principal.fromText('aaaaa-aa');
	code.callContext = { canisterId: realm, effectiveTarget: { canisterId: realm }, methodName: 'run', httpDetails: { status: 200 } } as never;
	return UnknownError.fromCode(code);
}

describe('an update the agent gave up on while it was still processing', () => {
	it('is polled for its reply', async () => {
		poll.mockResolvedValueOnce({ reply: IDL.encode([IDL.Text], ['{"ok":true,"installed":"role_manager"}']) });
		const actor = { run: vi.fn().mockRejectedValue(v4('processing')) };
		expect(await on(actor).run('extension_install', { extension: 'role_manager' })).toEqual({
			ok: true,
			installed: 'role_manager'
		});
		expect(poll).toHaveBeenCalledWith('agent', 'realm-id', REQUEST_ID);
	});

	it('is polled for its reply when the certificate says it was only received', async () => {
		poll.mockResolvedValueOnce({ reply: IDL.encode([IDL.Text], ['{"ok":true}']) });
		const actor = { run: vi.fn().mockRejectedValue(v4('received')) };
		expect(await on(actor).run('extension_install', { extension: 'vault' })).toEqual({ ok: true });
	});

	it('leaves other failures alone', async () => {
		await expect(stillProcessing({}, new Error('sign in first'))).rejects.toThrow('sign in first');
		await expect(stillProcessing({}, v4('unknown'))).rejects.toThrow('"unknown"');
		const actor = { read: vi.fn().mockRejectedValue(v4('processing')) };
		await expect(on(actor).read('me')).rejects.toThrow('"processing"');
	});
});

describe('a change that a visitor asks for', () => {
	it('is answered as the realm answers a read: sign in first', async () => {
		const code = new UncertifiedRejectUpdateErrorCode(
			REQUEST_ID as never,
			5,
			"Error from Canister aaaaa-aa: Canister called `ic0.trap` with message: 'sign in first'",
			'IC0503'
		);
		const actor = { run: vi.fn().mockRejectedValue(RejectError.fromCode(code)) };
		expect(await on(actor).run('extension_call', {})).toMatchObject({ ok: false, error: 'sign in first', denied: true });
	});
});

describe('a call that was filed for a member to approve instead of done', () => {
	const filed = (link: string) => `{"ok":true,"pending":"AC-3","approve_link":"${link}","expires_at":9}`;
	const confirmLink = '/delegations/confirm/AC-3';

	it('is noted once, whichever page made it', async () => {
		sentForApproval.set(null);
		const actor = { run: vi.fn().mockResolvedValue(filed(confirmLink)) };
		await on(actor).run('payment_account_add', { on_behalf_of: 'alice', address: 'a' });
		expect(get(sentForApproval)).toEqual({ action: 'AC-3', href: confirmLink, grantor: 'alice' });
	});

	it('is not noted for a call that was done, or a read', async () => {
		sentForApproval.set(null);
		const actor = {
			run: vi.fn().mockResolvedValue('{"ok":true,"proposal":"P-1"}'),
			read: vi.fn().mockResolvedValue(filed(confirmLink))
		};
		await on(actor).run('proposal_vote', { proposal: 'P-1' });
		await on(actor).read('action_get', {});
		expect(get(sentForApproval)).toBeNull();
	});

	it.each(['javascript:alert(1)', 'https://evil.example/delegations/confirm/AC-3', '//evil.example/delegations/confirm/AC-3'])(
		'is not noted when its link is not a confirm page of this realm: %s',
		async (link) => {
			sentForApproval.set(null);
			const actor = { run: vi.fn().mockResolvedValue(filed(link)) };
			await on(actor).run('payment_account_add', { on_behalf_of: 'alice', address: 'a' });
			expect(get(sentForApproval)).toBeNull();
		}
	);
});
