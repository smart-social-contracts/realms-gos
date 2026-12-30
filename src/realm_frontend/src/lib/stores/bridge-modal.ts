import { get, writable } from 'svelte/store';
import type { NotifyLevel } from '@realmsgos/extension-bridge';

export interface BridgeModalAction {
	id: string;
	label: string;
	tone?: 'primary' | 'secondary' | 'danger';
}

export interface BridgeModalRequest {
	title: string;
	body: string;
	actions: BridgeModalAction[];
	/** The extension that asked for the dialog, which it names; none for the realm's own. */
	from?: string;
	resolve: (actionId: string) => void;
	reject: (err: Error) => void;
}

export const bridgeModalRequest = writable<BridgeModalRequest | null>(null);

/** Why an extension's dialog was refused: it has one waiting already, behind the one shown. */
export const ONE_WAITING = 'The extension already has a dialog waiting, so this one was refused.';
/** Why an extension's dialogs were dropped: the extension was closed. */
export const EXTENSION_CLOSED = 'The extension was closed.';

/** The dialogs waiting behind the one shown, each with how to refuse it without touching the one shown. */
const modalQueue: { entry: BridgeModalRequest; abandon: (err: Error) => void }[] = [];

function finishCurrentModal(): void {
	bridgeModalRequest.set(null);
	pumpModalQueue();
}

function pumpModalQueue(): void {
	if (get(bridgeModalRequest) !== null) return;
	const next = modalQueue.shift();
	if (next) {
		bridgeModalRequest.set(next.entry);
	}
}

/**
 * Show a dialog, or queue it behind the one shown. An extension (`from`) has at most one dialog waiting: another is
 * refused (ONE_WAITING), so that no extension buries the realm's page in dialogs. The realm's own are never refused.
 */
export function requestBridgeModal(payload: {
	title: string;
	body: string;
	actions: BridgeModalAction[];
	from?: string;
}): Promise<{ actionId: string }> {
	return new Promise((resolve, reject) => {
		if (payload.from && modalQueue.some(({ entry }) => entry.from === payload.from)) {
			reject(new Error(ONE_WAITING));
			return;
		}
		const entry: BridgeModalRequest = {
			...payload,
			resolve: (actionId) => {
				resolve({ actionId });
				finishCurrentModal();
			},
			reject: (err) => {
				reject(err);
				finishCurrentModal();
			},
		};

		if (get(bridgeModalRequest) !== null) {
			modalQueue.push({ entry, abandon: reject });
		} else {
			bridgeModalRequest.set(entry);
		}
	});
}

/** Drop every dialog of extension `from`, the one shown and those waiting: it was closed (EXTENSION_CLOSED). */
export function dropBridgeModalsFrom(from: string): void {
	for (let i = modalQueue.length - 1; i >= 0; i--) {
		if (modalQueue[i].entry.from === from) modalQueue.splice(i, 1)[0].abandon(new Error(EXTENSION_CLOSED));
	}
	const shown = get(bridgeModalRequest);
	if (shown?.from === from) shown.reject(new Error(EXTENSION_CLOSED)); // and the next one shows
}

export function dismissBridgeModal(): void {
	get(bridgeModalRequest)?.reject(new Error('Modal dismissed'));
}

function showCloseModal(
	title: string,
	body: string,
	tone: BridgeModalAction['tone'],
	from?: string
): Promise<void> {
	return requestBridgeModal({
		title,
		body,
		actions: [{ id: 'close', label: 'Close', tone }],
		from,
	})
		.then(() => {})
		.catch((err) => {
			if (err?.message === ONE_WAITING) console.warn(`[bridge-modal] a notice from ${from} was dropped: it has one waiting`);
		});
}

export function showBridgeAlert(payload: { title?: string; body: string; from?: string }): Promise<void> {
	return showCloseModal(payload.title ?? 'Something went wrong', payload.body, 'secondary', payload.from);
}

export function showBridgeNotice(payload: { title?: string; body: string; from?: string }): Promise<void> {
	return showCloseModal(payload.title ?? 'Done', payload.body, 'primary', payload.from);
}

/** A notice extension `from` shows the member: the dialog names it. */
export function showBridgeNotify(
	level: NotifyLevel | 'warning',
	message: string,
	from?: string,
): Promise<void> {
	switch (level) {
		case 'error':
			return showBridgeAlert({ body: message, from });
		case 'success':
			return showBridgeNotice({ body: message, from });
		default:
			return showBridgeNotice({ title: 'Notice', body: message, from });
	}
}

/** Clears queue state between tests. */
export function resetBridgeModalQueueForTests(): void {
	modalQueue.length = 0;
	bridgeModalRequest.set(null);
}
