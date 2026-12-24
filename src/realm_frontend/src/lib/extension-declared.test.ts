import { describe, expect, it, vi } from 'vitest';

const quarter = vi.hoisted(() => ({ read: vi.fn(async () => ({ ok: true, read: true })), run: vi.fn(async () => ({ ok: true })) }));
vi.mock('$lib/realm', () => ({ quarter }));

const { declaredCalls } = await import('./extension-declared');
const { extensionBackend } = await import('./realm-extension-sdk');

describe('an extension inside the page', () => {
	const calls = declaredCalls('board', new Set(['proposal_list', 'notification_list']));

	it('reaches the operations its manifest declares', async () => {
		expect(await calls.operation(true)('proposal_list', { count: 5 })).toEqual({ ok: true, read: true });
		expect(quarter.read).toHaveBeenCalledWith('proposal_list', { count: 5 });
	});

	it('reaches no other, through its backend handle too', async () => {
		const backend = extensionBackend('board', calls.operation(true), calls.operation(false));
		expect(await backend.run('transfer_create', { amount: 1 })).toEqual({
			ok: false,
			error: 'board does not declare the operation transfer_create in its manifest'
		});
		expect(await backend.read('user_list')).toMatchObject({ ok: false });
		expect(quarter.run).not.toHaveBeenCalled();
	});

	it('calls only its own backend', async () => {
		const backend = extensionBackend('board', calls.operation(true), calls.operation(false));
		expect(await backend.extension_sync_call('realm_settings', 'get_realm_stage')).toEqual({
			success: false,
			response: "board may call only its own backend, not realm_settings's"
		});
		expect(quarter.run).not.toHaveBeenCalled();
		await backend.extension_sync_call('board', 'greet', '{"who":"x"}');
		expect(quarter.run).toHaveBeenCalledWith('extension_call', { extension: 'board', function: 'greet', args: { who: 'x' } });
	});

	it('uses a host helper only when every operation it calls is declared', async () => {
		const load = vi.fn(async () => 'loaded');
		expect(await calls.declaring(['notification_list'], load)()).toBe('loaded');
		await expect(calls.declaring(['crypto_public_key', 'crypto_derive_key'], load)()).rejects.toThrow(
			'board does not declare the operation crypto_public_key in its manifest'
		);
		expect(load).toHaveBeenCalledTimes(1);
	});
});
