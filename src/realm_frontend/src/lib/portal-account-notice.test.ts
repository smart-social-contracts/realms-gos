import { get, readable } from 'svelte/store';
import { describe, expect, it, vi } from 'vitest';

vi.mock('svelte-i18n', () => ({ _: readable((key: string) => `t:${key}`) }));

const { noticeOtherAccount } = await import('./portal-account-notice');
const { bridgeModalRequest, resetBridgeModalQueueForTests } = await import('./stores/bridge-modal');

describe('when the portal holds another account', () => {
	it('the member is told once, in one sentence, that the page keeps its account', () => {
		resetBridgeModalQueueForTests();
		noticeOtherAccount();
		expect(get(bridgeModalRequest)).toMatchObject({
			title: 't:portal_session.other_account_title',
			body: 't:portal_session.other_account_body'
		});
		resetBridgeModalQueueForTests();
		noticeOtherAccount();
		expect(get(bridgeModalRequest)).toBeNull();
	});
});
