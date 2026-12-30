<script lang="ts">
	import { untrack } from 'svelte';
	import { _ } from 'svelte-i18n';
	import { get } from 'svelte/store';
	// @ts-ignore
	import { quarterBackend, quarterBackendStore } from '$lib/canisters.js';
	import { must, quarter, RealmError, type Reply } from '$lib/realm';
	import { deriveMySharingVetKey, getSharingRootPublicKey } from '$lib/crypto/sharing';
	import { encryptAddress, normalizeAddress, openAddress } from '$lib/crypto/memberEmail';
	import { localizeBackendError, parseBackendError } from '$lib/utils/backendError';
	import { fmtTime } from '$lib/utils/dates';
	import { showBridgeAlert, showBridgeNotice } from '$lib/stores/bridge-modal';

	/**
	 * The member's email address (realms-gos#893), kept on their home quarter as two vetKeys ciphertexts: one the
	 * realm's Email senders open, one only the member opens, to see it here again. The senders are shown before the
	 * member gives an address; a sender mails a code to prove it, and then the notices addressed to the member, as
	 * their title and a link.
	 */
	let { principal }: { principal: string } = $props();

	type Sender = { principal: string; name: string; since: number };
	type Address = {
		own_copy: string;
		verified: boolean;
		enabled: boolean;
		bounced: boolean;
		code: '' | 'asked' | 'sent';
		code_expires: number;
		tries_left: number;
	};

	let senders = $state<Sender[]>([]);
	let epoch = $state(0);
	let mine = $state<Address | null>(null);
	let stored = $state(''); // the address in ``mine``, as the member's own copy opens
	let typed = $state('');
	let code = $state('');
	let loading = $state(true);
	let loadError = $state('');
	let busy = $state(''); // the action under way: send, verify, enable or delete
	let loads = 0;

	const tr = (key: string) => get(_)(key);
	const typedAddress = $derived(normalizeAddress(typed));
	const asksForCode = $derived(
		Boolean(typedAddress) && (typedAddress !== stored || !mine?.verified || mine.bounced)
	);

	$effect(() => {
		$quarterBackendStore; // members live on their home quarter, which activates after the capital answered
		const who = principal;
		untrack(() => {
			if (who) void load();
		});
	});

	async function load() {
		const run = ++loads;
		try {
			const status = await must(quarter.read('email_status'));
			if (run !== loads) return;
			[senders, epoch, mine, loadError] = [status.senders, status.epoch, status.email, ''];
			stored = mine ? await ownAddress(mine.own_copy) : '';
			if (run === loads) typed = stored;
		} catch (e: any) {
			if (run === loads) loadError = localizeBackendError(e.message, tr, 'errors.request_failed');
		} finally {
			if (run === loads) loading = false;
		}
	}

	/** The address in the member's own copy; empty when it cannot be opened here. */
	async function ownAddress(ownCopy: string): Promise<string> {
		try {
			const { vetKey } = await deriveMySharingVetKey(quarterBackend, principal);
			return openAddress(vetKey, ownCopy);
		} catch (e) {
			console.warn('Could not open the own copy of the email address:', e);
			return '';
		}
	}

	function kept(reply: Reply) {
		if (!reply.ok) throw new RealmError(reply.error);
		mine = reply.email ?? null;
		return reply;
	}

	/** Do ``action`` as ``name``, showing what the realm refused. */
	async function act(name: string, action: () => Promise<void>) {
		busy = name;
		try {
			await action();
		} catch (e: any) {
			void showBridgeAlert({ body: localizeBackendError(e.message, tr, 'errors.request_failed') });
		} finally {
			busy = '';
		}
	}

	/** Encrypt the address for the realm's senders and for the member, and give it; once more if the senders changed
	 * meanwhile, for the new epoch. */
	async function give(address: string) {
		const dpk = await getSharingRootPublicKey(quarterBackend);
		let reply = await quarter.run('email_set', { ...encryptAddress(dpk, epoch, principal, address), epoch });
		if (!reply.ok && parseBackendError(reply.error).code === 'email_epoch_changed') {
			epoch = (await must(quarter.read('email_status'))).epoch;
			reply = await quarter.run('email_set', { ...encryptAddress(dpk, epoch, principal, address), epoch });
		}
		kept(reply);
		stored = address;
	}

	const sendCode = () =>
		act('send', async () => {
			if (!typedAddress) throw new Error(tr('errors.email_invalid'));
			await give(typedAddress);
			code = '';
			void showBridgeNotice({ title: tr('settings.email_code_sent_title'), body: tr('settings.email_code_sent_body') });
		});

	const verify = () =>
		act('verify', async () => {
			if (!code.trim()) throw new Error(tr('errors.email_code_required'));
			const reply = await quarter.run('email_verify', { code: code.trim() });
			if (!reply.ok) mine = (await must(quarter.read('email_status'))).email; // a wrong code used a try
			kept(reply);
			code = '';
			void showBridgeNotice({ title: tr('settings.email_verified_title'), body: tr('settings.email_verified_body') });
		});

	const setEnabled = (enabled: boolean) =>
		act('enable', async () => {
			kept(await quarter.run('email_enable', { enabled }));
		});

	const remove = () =>
		act('delete', async () => {
			kept(await quarter.run('email_delete'));
			[stored, typed, code] = ['', '', ''];
			void showBridgeNotice({ title: tr('settings.email_deleted_title'), body: tr('settings.email_deleted_body') });
		});
</script>

<div class="p-4 bg-gray-50 rounded border border-gray-200 dark:bg-gray-800 dark:border-gray-700" data-testid="member-email">
	<p class="text-sm text-gray-600 dark:text-gray-400 mb-4">{$_('settings.email_description')}</p>

	{#if loading}
		<p class="text-sm text-gray-500 dark:text-gray-400">{$_('common.loading')}</p>
	{:else if loadError}
		<p class="text-sm text-red-600 dark:text-red-400">{loadError}</p>
	{:else}
		<div class="space-y-4">
			{#if senders.length === 0}
				<p class="text-sm text-amber-700 dark:text-amber-400" data-testid="email-no-senders">{$_('settings.email_no_senders')}</p>
			{:else}
				<div data-testid="email-readers">
					<p class="text-sm font-medium text-gray-700 dark:text-gray-300">{$_('settings.email_readers')}</p>
					<ul class="mt-1 text-sm text-gray-600 dark:text-gray-400 list-disc pl-5">
						{#each senders as s (s.principal)}
							<li>
								{$_('settings.email_reader', { values: { name: s.name, principal: s.principal, date: fmtTime(s.since) } })}
							</li>
						{/each}
					</ul>
				</div>

				<div>
					<label for="user-email" class="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
						{$_('settings.email_address')}
					</label>
					<div class="flex flex-wrap items-center gap-2">
						<input
							id="user-email"
							type="email"
							autocomplete="email"
							bind:value={typed}
							placeholder="you@example.org"
							class="flex-1 min-w-[12rem] px-3 py-2 border border-gray-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 dark:bg-gray-700 dark:border-gray-600 dark:text-white"
						/>
						{#if mine?.verified && !mine.bounced && typedAddress === stored}
							<span class="text-sm font-medium text-green-600 dark:text-green-400">{$_('settings.email_verified')}</span>
						{/if}
						{#if asksForCode}
							<button
								type="button"
								onclick={sendCode}
								disabled={busy !== ''}
								class="px-4 py-2 text-sm font-medium text-white bg-blue-600 rounded-lg hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
							>
								{busy === 'send' ? $_('settings.email_sending') : $_('settings.email_send_code')}
							</button>
						{/if}
					</div>
				</div>
			{/if}

			{#if mine?.bounced}
				<p class="text-sm text-amber-700 dark:text-amber-400">{$_('settings.email_bounced')}</p>
			{/if}
			{#if mine?.code === 'asked'}
				<p class="text-sm text-gray-600 dark:text-gray-400" data-testid="email-code-asked">{$_('settings.email_code_on_its_way')}</p>
			{:else if mine?.code === 'sent'}
				<div>
					<label for="user-email-verify-code" class="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
						{$_('settings.email_code')}
					</label>
					<div class="flex flex-wrap items-center gap-2">
						<input
							id="user-email-verify-code"
							type="text"
							inputmode="numeric"
							autocomplete="one-time-code"
							maxlength="6"
							bind:value={code}
							placeholder="123456"
							class="w-36 px-3 py-2 border border-gray-300 rounded-lg text-sm tracking-widest focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 dark:bg-gray-700 dark:border-gray-600 dark:text-white"
						/>
						<button
							type="button"
							onclick={verify}
							disabled={busy !== '' || !code.trim()}
							class="px-4 py-2 text-sm font-medium text-white bg-blue-600 rounded-lg hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
						>
							{busy === 'verify' ? $_('settings.email_verifying') : $_('settings.email_verify')}
						</button>
					</div>
					<p class="mt-1 text-xs text-gray-500 dark:text-gray-400">
						{$_('settings.email_code_until', { values: { time: fmtTime(mine.code_expires), tries: mine.tries_left } })}
					</p>
				</div>
			{/if}

			{#if mine}
				<div class="flex items-center gap-3">
					<label for="user-email-enabled" class="relative inline-flex items-center cursor-pointer">
						<input
							id="user-email-enabled"
							type="checkbox"
							checked={mine.enabled}
							disabled={busy !== ''}
							onchange={(e) => setEnabled((e.currentTarget as HTMLInputElement).checked)}
							class="sr-only peer"
						/>
						<div class="w-11 h-6 bg-gray-200 rounded-full peer peer-checked:bg-blue-600 peer-focus:ring-2 peer-focus:ring-blue-300 dark:bg-gray-600 dark:peer-focus:ring-blue-800 after:content-[''] after:absolute after:top-0.5 after:left-[2px] after:bg-white after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:after:translate-x-full"></div>
					</label>
					<div>
						<span class="text-sm font-medium text-gray-700 dark:text-gray-300">{$_('settings.email_enable')}</span>
						<p class="text-xs text-gray-500 dark:text-gray-400">{$_('settings.email_enable_help')}</p>
					</div>
				</div>

				<button
					type="button"
					onclick={remove}
					disabled={busy !== ''}
					class="px-4 py-2 text-sm font-medium text-red-700 bg-white border border-red-300 rounded-lg hover:bg-red-50 disabled:opacity-50 disabled:cursor-not-allowed transition-colors dark:bg-gray-800 dark:text-red-400 dark:border-red-700"
				>
					{busy === 'delete' ? $_('settings.email_deleting') : $_('settings.email_delete')}
				</button>
			{/if}
		</div>
	{/if}
</div>
