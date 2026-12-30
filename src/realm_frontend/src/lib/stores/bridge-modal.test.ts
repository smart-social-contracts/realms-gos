import { afterEach, describe, expect, it, vi } from 'vitest';
import { get } from 'svelte/store';
import {
	EXTENSION_CLOSED,
	ONE_WAITING,
	bridgeModalRequest,
	dropBridgeModalsFrom,
	requestBridgeModal,
	resetBridgeModalQueueForTests,
	showBridgeAlert,
	showBridgeNotice,
	showBridgeNotify,
} from './bridge-modal';

const dialog = (from: string | undefined, body: string) =>
	requestBridgeModal({ from, title: 't', body, actions: [{ id: 'ok', label: 'OK' }] });

afterEach(() => {
	resetBridgeModalQueueForTests();
});

describe('showBridgeAlert', () => {
	it('opens modal with default title and close action', async () => {
		const promise = showBridgeAlert({ body: 'Something broke' });
		const request = get(bridgeModalRequest);
		expect(request).not.toBeNull();
		expect(request?.title).toBe('Something went wrong');
		expect(request?.body).toBe('Something broke');
		expect(request?.actions).toEqual([{ id: 'close', label: 'Close', tone: 'secondary' }]);
		request?.resolve('close');
		await promise;
		expect(get(bridgeModalRequest)).toBeNull();
	});

	it('uses custom title when provided', () => {
		void showBridgeAlert({ title: 'Custom', body: 'Details' });
		const request = get(bridgeModalRequest);
		expect(request?.title).toBe('Custom');
		request?.resolve('close');
	});

	it('swallows dismiss', async () => {
		const promise = showBridgeAlert({ body: 'err' });
		const request = get(bridgeModalRequest);
		request?.reject(new Error('Modal dismissed'));
		await promise;
		expect(get(bridgeModalRequest)).toBeNull();
	});
});

describe('showBridgeNotice', () => {
	it('opens a success modal with a primary close action', async () => {
		const promise = showBridgeNotice({
			title: 'Verification code sent',
			body: 'Check your inbox for a 6-digit code.',
		});
		const request = get(bridgeModalRequest);
		expect(request?.title).toBe('Verification code sent');
		expect(request?.body).toBe('Check your inbox for a 6-digit code.');
		expect(request?.actions).toEqual([{ id: 'close', label: 'Close', tone: 'primary' }]);
		request?.resolve('close');
		await promise;
		expect(get(bridgeModalRequest)).toBeNull();
	});
});

describe('modal queue', () => {
	it('queues sequential alerts and shows them one at a time', async () => {
		const first = showBridgeAlert({ body: 'First' });
		const second = showBridgeAlert({ body: 'Second' });

		const firstRequest = get(bridgeModalRequest);
		expect(firstRequest?.body).toBe('First');
		firstRequest?.resolve('close');
		await first;

		const secondRequest = get(bridgeModalRequest);
		expect(secondRequest?.body).toBe('Second');
		secondRequest?.resolve('close');
		await second;

		expect(get(bridgeModalRequest)).toBeNull();
	});

	it('queues sequential notices after an alert', async () => {
		const first = showBridgeAlert({ body: 'Error first' });
		const second = showBridgeNotice({ body: 'Done second' });

		expect(get(bridgeModalRequest)?.body).toBe('Error first');
		get(bridgeModalRequest)?.resolve('close');
		await first;

		expect(get(bridgeModalRequest)?.body).toBe('Done second');
		get(bridgeModalRequest)?.resolve('close');
		await second;

		expect(get(bridgeModalRequest)).toBeNull();
	});
});

describe("an extension's dialogs", () => {
	it('wait at most one behind the one shown; another is refused, and other extensions and the realm still queue', async () => {
		const shown = dialog('board', 'one');
		const waiting = dialog('board', 'two');
		await expect(dialog('board', 'three')).rejects.toThrow(ONE_WAITING);
		const other = dialog('vault', 'other');
		const realm = dialog(undefined, 'realm');
		const realmAgain = dialog(undefined, 'realm again');
		expect(get(bridgeModalRequest)?.body).toBe('one');
		const order: string[] = [];
		for (const next of [shown, waiting, other, realm, realmAgain]) {
			order.push(get(bridgeModalRequest)!.body);
			get(bridgeModalRequest)!.resolve('ok');
			await next;
		}
		expect(order).toEqual(['one', 'two', 'other', 'realm', 'realm again']);
	});

	it('drop a notice past the one waiting with a warning', async () => {
		const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
		void dialog('board', 'one');
		void showBridgeNotify('info', 'two', 'board');
		await showBridgeNotify('info', 'three', 'board');
		expect(warn).toHaveBeenCalledWith(expect.stringContaining('a notice from board was dropped'));
		warn.mockRestore();
	});

	it('go when the extension is closed, the one shown and the one waiting; the others then show', async () => {
		const shown = dialog('board', 'one');
		const waiting = dialog('board', 'two');
		const other = dialog('vault', 'other');
		dropBridgeModalsFrom('board');
		await expect(shown).rejects.toThrow(EXTENSION_CLOSED);
		await expect(waiting).rejects.toThrow(EXTENSION_CLOSED);
		expect(get(bridgeModalRequest)?.body).toBe('other');
		get(bridgeModalRequest)!.resolve('ok');
		await other;
		expect(get(bridgeModalRequest)).toBeNull();
	});
});
