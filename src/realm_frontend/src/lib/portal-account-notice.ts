import { get } from 'svelte/store';
import { _ } from 'svelte-i18n';
import { showBridgeNotice } from '$lib/stores/bridge-modal';

let told = false;

/**
 * Tells the member, once per page, that the portal now holds another account and that this page keeps the one it
 * signed in with (portal-bridge.ts, `portal:other-account`).
 */
export function noticeOtherAccount(): void {
	if (told) return;
	told = true;
	const t = get(_);
	void showBridgeNotice({
		title: t('portal_session.other_account_title'),
		body: t('portal_session.other_account_body')
	});
}
