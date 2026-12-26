<script lang="ts">
	import MetaTag from '../../utils/MetaTag.svelte';
	import IdentityCard from '../../utils/settings/IdentityCard.svelte';
	import { imagesPath } from '../../utils/variables';
	import { Button, Card, Heading, Input, Label, P, Spinner, Toggle } from 'flowbite-svelte';
	import { FingerprintOutline } from 'flowbite-svelte-icons';
	import { backend, backendReady, quarterBackendStore } from '$lib/canisters';
	import { must, quarter, read, run } from '$lib/realm';
	import ProfilePicture from '$lib/components/ProfilePicture.svelte';
	import { onMount, untrack } from 'svelte';
	import { get } from 'svelte/store';
	import { isAuthenticated, principal } from '$lib/stores/auth';
	import {
		checkEncryption,
		openStoredPrivateData,
		readyToSave,
		saveEncryptedPrivateData,
		type SaveOutcome,
		type StoredPrivateData
	} from '$lib/crypto/privateData';
	import { userScope } from '$lib/crypto/sharing';
	import { audienceStates, holdersOf, shareRecipients, type ShareState } from '$lib/crypto/shareAudiences';
	import { _ } from 'svelte-i18n';

	function t(key: string, values?: Record<string, unknown>) {
		return get(_)(key, values);
	}

	const path: string = '/identities';
	const description: string = '';
	const metaTitle: string = '';
	const subtitle: string = '';

	interface IdentityProvider {
		extensionName: string;
		name: string;
		providerUrl: string;
		logo: string;
		description: string;
		verified: boolean;
	}

	// Per-section loading states
	let publicDataLoaded = $state(false);
	let privateDataLoaded = $state(false);
	// No realm operation lists identity-provider extensions yet.
	let identitiesLoading = $state(false);
	let identityProviders: IdentityProvider[] = $state([]);

	// Public data
	let nickname = $state('');
	let userId = $state('');
	let avatar = $state('');
	let publicSaving = $state(false);
	let publicMessage = $state('');

	// Private data
	let privateData: Record<string, string> = $state({});
	let privateSaving = $state(false);
	let privateMessage = $state('');
	/** null = not probed yet; do not treat that as "unavailable". */
	let encryptionAvailable: boolean | null = $state(null);
	let encryptionError = $state('');
	/** Only a realm without vetKeys keeps private data unencrypted (checkEncryption). */
	let plaintextAllowed = $state(false);
	/**
	 * The private data the realm holds, as the page read it: what a save writes back if it cannot share the key. Not
	 * known (``stored`` null) or not opened, nothing is saved over it (readyToSave).
	 */
	let current: StoredPrivateData = $state({ stored: null, opened: false, encrypted: false, data: {} });
	/** The member asked to replace data that cannot be opened, and is asked to confirm. */
	let confirmReplace = $state(false);
	const ANON_PRINCIPAL = '2vxsx-fae';

	// Data sharing (consent-based, via vetKey crypto groups — issue #215)
	interface ShareAudience {
		id: string;
		label: string;
		type: string;
		principals: string[];
	}
	let sharingLoaded = $state(false);
	let sharingSaving = $state(false);
	let sharingMessage = $state('');
	let sharingOk = $state(false);
	let audiences: ShareAudience[] = $state([]);
	let selectedAudiences: Record<string, boolean> = $state({});
	let audienceState: Record<string, ShareState> = $state({});
	/** Partly shared departments the member stopped sharing with: their holders lose the key at the next save. */
	let stoppedAudiences: Record<string, boolean> = $state({});
	let currentlySharedWith: string[] = $state([]);

	const privateDataFields = $derived([
		{ key: 'first_name', label: $_('identities.first_name'), type: 'text' },
		{ key: 'last_name', label: $_('identities.last_name'), type: 'text' },
		{ key: 'photo', label: $_('identities.photo_url'), type: 'url' },
		{ key: 'birth_date', label: $_('identities.birth_date'), type: 'date' },
		{ key: 'address', label: $_('identities.address'), type: 'text' },
		{ key: 'email', label: $_('identities.email'), type: 'email' },
		{ key: 'phone', label: $_('identities.phone'), type: 'tel' }
	]);

	function signedInPrincipal(): string {
		const p = (get(principal) as string) || '';
		return p && p !== ANON_PRINCIPAL ? p : '';
	}

	async function waitForSignedInActor(timeoutMs = 15000): Promise<string> {
		await backendReady;
		const existing = signedInPrincipal();
		if (existing) return existing;

		return new Promise((resolve) => {
			const deadline = Date.now() + timeoutMs;
			let settled = false;
			let timer: ReturnType<typeof setInterval> | undefined;
			const finish = (value: string) => {
				if (settled) return;
				settled = true;
				if (timer) clearInterval(timer);
				unsubAuth();
				unsubPrincipal();
				resolve(value);
			};
			const unsubAuth = isAuthenticated.subscribe(() => {
				const p = signedInPrincipal();
				if (p) finish(p);
			});
			const unsubPrincipal = principal.subscribe(() => {
				const p = signedInPrincipal();
				if (p) finish(p);
			});
			timer = setInterval(() => {
				const p = signedInPrincipal();
				if (p) finish(p);
				else if (Date.now() >= deadline) finish('');
			}, 200);
		});
	}

	onMount(() => {
		let cancelled = false;
		let loadedFor = '';

		async function loadForCurrentUser() {
			const owner = signedInPrincipal();
			if (!owner || owner === loadedFor) return;
			loadedFor = owner;
			privateDataLoaded = false;
			sharingLoaded = false;
			encryptionAvailable = null;
			encryptionError = '';
			await Promise.all([loadPrivateData(), loadSharingStatus()]);
		}

		void (async () => {
			await waitForSignedInActor();
			if (!cancelled) await loadForCurrentUser();
		})();

		const unsub = isAuthenticated.subscribe((auth) => {
			if (auth && signedInPrincipal()) void loadForCurrentUser();
		});

		return () => {
			cancelled = true;
			unsub();
		};
	});

	async function probeEncryption(): Promise<boolean> {
		const owner = signedInPrincipal();
		plaintextAllowed = false;
		if (!owner) {
			encryptionError = t('identities.not_signed_in');
			return false;
		}
		const check = await checkEncryption(backend, owner);
		if (check.available) return true;
		console.warn('Encryption probe failed:', check.reason);
		encryptionError = check.reason;
		plaintextAllowed = check.plaintextAllowed;
		return false;
	}

	// A member's public profile is on their quarter: it is read again whenever this tab's quarter-aware actor changes,
	// as Settings reads it, and a read the quarter switched under is dropped.
	let publicLoads = 0;
	$effect(() => {
		$quarterBackendStore;
		untrack(() => void loadPublicData());
	});

	async function loadPublicData() {
		const load = ++publicLoads;
		try {
			const me = await quarter.read('me');
			if (load === publicLoads && me.ok) {
				nickname = me.user.nickname || '';
				userId = me.user.id;
				avatar = me.user.avatar || '';
			}
		} catch (err) {
			console.error('Error loading public data:', err);
		} finally {
			if (load === publicLoads) publicDataLoaded = true;
		}
	}

	/** Show the private data as read: its fields when the page could open it, an empty form otherwise. */
	function showStored(found: StoredPrivateData) {
		current = found;
		privateData = found.opened ? { ...found.data } : {};
		if (found.encrypted) encryptionAvailable = true;
	}

	async function loadPrivateData() {
		encryptionAvailable = null;
		encryptionError = '';
		confirmReplace = false;
		try {
			const owner = signedInPrincipal();
			if (!owner) {
				encryptionAvailable = false;
				encryptionError = t('identities.not_signed_in');
				return;
			}
			showStored(await openStoredPrivateData(backend, owner, read));
			if (encryptionAvailable !== true) {
				encryptionAvailable = await probeEncryption();
			}
		} catch (err) {
			console.error('Error loading private data:', err);
			if (encryptionAvailable !== true) {
				encryptionAvailable = await probeEncryption();
			}
		} finally {
			privateDataLoaded = true;
		}
	}

	async function loadSharingStatus() {
		try {
			const owner = signedInPrincipal();
			if (!owner) return;
			const scope = userScope(owner);

			const holders: string[] = [];
			for (let from: number | null = 1; from; ) {
				const page = await read('crypto_access', { scope, from, count: 500 });
				if (!page.ok) break;
				holders.push(...page.principals);
				from = page.next;
			}
			currentlySharedWith = holders.filter((p) => p !== owner);

			const found: ShareAudience[] = [];
			for (let from: number | null = 1; from; ) {
				const page = await must(read('department_list', { from, count: 100 }));
				const departments = await Promise.all(
					page.departments.map((d: { id: string }) => must(read('department_get', { department: d.id })))
				);
				for (const { department, positions } of departments) {
					found.push({
						id: `dept:${department.id}`,
						label: department.id,
						type: 'department',
						principals: positions.flatMap((p: any) => p.holders.map((h: any) => h.user))
					});
				}
				from = page.next;
			}
			audiences = found.filter((a) => a.principals.length > 0);
			showSharing(owner);
		} catch (e) {
			console.warn('loadSharingStatus failed:', e);
		} finally {
			sharingLoaded = true;
		}
	}

	// A department is shown as selected only when every member holds an envelope; one where only some do is shown
	// as partly shared, and a save adds no one to it unless the member turns it on.
	function showSharing(owner: string) {
		audienceState = audienceStates(audiences, currentlySharedWith, owner);
		selectedAudiences = Object.fromEntries(audiences.map((a) => [a.id, audienceState[a.id] === 'shared']));
		stoppedAudiences = {};
	}

	function selectedRecipients(owner: string): string[] {
		return shareRecipients(audiences, audienceState, selectedAudiences, currentlySharedWith, owner, stoppedAudiences);
	}

	async function savePublicProfile() {
		publicSaving = true;
		publicMessage = '';
		try {
			const response = await quarter.run('profile_update', { nickname: nickname.trim() });
			if (response.ok) {
				publicMessage = t('identities.public_updated');
			} else {
				publicMessage = t('identities.public_update_failed');
			}
		} catch (err) {
			console.error('Error updating public profile:', err);
			publicMessage = t('identities.public_update_error');
		} finally {
			publicSaving = false;
		}
	}

	function detail(reason: string): string {
		return reason ? `: ${reason}` : '';
	}

	function savedMessage(outcome: SaveOutcome, recipients: number): string {
		switch (outcome.status) {
			case 'saved':
				return recipients > 0
					? t('identities.private_saved_shared', { values: { count: recipients } })
					: t('identities.private_saved_encrypted');
			case 'revoke_failed':
				return t('identities.private_saved_revoke_failed', {
					values: { count: outcome.notRevoked.length, detail: detail(outcome.reason) }
				});
			case 'not_saved':
				return t('identities.private_not_saved_grant', { values: { detail: detail(outcome.reason) } });
			case 'unreadable':
				return t('identities.private_unreadable', { values: { detail: detail(outcome.reason) } });
		}
	}

	const NOT_READY = {
		not_known: 'identities.private_unread_notice',
		not_opened: 'identities.private_locked_notice',
		loaded: 'identities.private_loaded_check'
	} as const;

	/**
	 * Returns whether the data was saved, and shared as chosen. ``replace``: the member confirmed replacing stored data
	 * the page cannot open.
	 */
	async function savePrivateData(replace = false): Promise<boolean> {
		privateSaving = true;
		privateMessage = '';
		try {
			if (encryptionAvailable === null) {
				privateMessage = t('identities.encryption_checking');
				return false;
			}
			const owner = signedInPrincipal();
			if (!owner) {
				privateMessage = t('identities.not_signed_in');
				return false;
			}
			const readiness = await readyToSave(current, () => openStoredPrivateData(backend, owner, read), replace);
			if (readiness.current !== current) showStored(readiness.current);
			if (!readiness.ready) {
				privateMessage = t(NOT_READY[readiness.why]);
				return false;
			}
			confirmReplace = false;
			// A failure to encrypt may have passed: ask again before saving anything.
			if (encryptionAvailable === false) encryptionAvailable = await probeEncryption();
			if (encryptionAvailable !== true) {
				if (!plaintextAllowed) {
					privateMessage = t('identities.private_not_saved_retry', { values: { detail: detail(encryptionError) } });
					return false;
				}
				const plain = JSON.stringify(privateData);
				const response = await run('private_data_update', { private_data: plain });
				if (response.ok) current = { stored: plain, opened: true, encrypted: false, data: { ...privateData } };
				privateMessage = response.ok
					? t('identities.private_saved_unencrypted')
					: t('identities.private_update_failed');
				return response.ok;
			}

			const recipients = selectedRecipients(owner);
			const outcome = await saveEncryptedPrivateData(backend, run, {
				owner,
				recipients,
				data: privateData,
				previous: current.stored ?? '',
				holders: currentlySharedWith
			});
			// Unless nothing changed, the realm now holds what the form shows.
			if (outcome.status !== 'not_saved') {
				current = { stored: outcome.stored, opened: true, encrypted: true, data: { ...privateData } };
			}
			if (outcome.status === 'saved' || outcome.status === 'revoke_failed') {
				currentlySharedWith = outcome.holders;
				showSharing(owner);
			}
			privateMessage = savedMessage(outcome, recipients.length);
			return outcome.status === 'saved';
		} catch (err) {
			console.error('Error updating private data:', err);
			privateMessage = t('identities.private_update_error');
			return false;
		} finally {
			privateSaving = false;
		}
	}

	async function replacePrivateData() {
		confirmReplace = false;
		await savePrivateData(true);
	}

	async function saveSharingSettings() {
		if (encryptionAvailable !== true) return;
		sharingSaving = true;
		sharingMessage = '';
		try {
			sharingOk = await savePrivateData();
			sharingMessage = sharingOk ? t('identities.sharing_updated') : privateMessage || t('identities.sharing_update_failed');
		} catch {
			sharingOk = false;
			sharingMessage = t('identities.sharing_update_failed');
		} finally {
			sharingSaving = false;
		}
	}
</script>

<MetaTag
	path={path}
	description={description || $_('identities.meta_description')}
	title={metaTitle || $_('identities.page_title')}
	subtitle={subtitle || $_('identities.page_subtitle')}
/>

<div class="mt-4 space-y-6 px-4 md:px-6">
	<h1 class="text-2xl font-bold text-gray-900 dark:text-white">{$_('chrome.account')}</h1>
	<!-- Public Data -->
	<Card size="xl">
		<Heading tag="h3" class="mb-2 text-xl font-bold dark:text-white">{$_('identities.public_data')}</Heading>
		<p class="mb-4 text-sm text-gray-500 dark:text-gray-400">
			{$_('identities.public_data_help')}
		</p>
		{#if !publicDataLoaded}
			<div class="flex justify-center items-center py-8">
				<Spinner size="6" />
			</div>
		{:else}
			<ProfilePicture user={userId || $principal} {avatar}>
				<div class="flex-1">
					<Label for="nickname" class="mb-2">{$_('identities.nickname')}</Label>
					<Input id="nickname" bind:value={nickname} placeholder={$_('identities.nickname_placeholder')} maxlength={40} />
				</div>
			</ProfilePicture>
			{#if publicMessage}
				<p class="mt-3 text-sm {publicMessage.includes('success') ? 'text-green-600' : 'text-red-600'}">{publicMessage}</p>
			{/if}
			<div class="mt-4">
				<Button size="sm" color="alternative" on:click={savePublicProfile} disabled={publicSaving}>
					{publicSaving ? $_('identities.saving') : $_('buttons.save')}
				</Button>
			</div>
		{/if}
	</Card>

	<!-- Private Data -->
	<Card size="xl">
		<Heading tag="h3" class="mb-2 text-xl font-bold dark:text-white">{$_('identities.private_data')}</Heading>
		{#if !privateDataLoaded}
			<div class="flex justify-center items-center py-8">
				<Spinner size="6" />
				<span class="ml-3 text-sm text-gray-500">{$_('identities.decrypting')}</span>
			</div>
		{:else}
			{#if encryptionAvailable === true}
				<div class="mb-4 p-3 bg-green-50 dark:bg-green-900/20 border border-green-200 dark:border-green-800 rounded-lg">
					<p class="text-sm text-green-800 dark:text-green-200">
						&#x1f512; {$_('identities.encrypted_banner')}
					</p>
				</div>
			{:else if encryptionAvailable === false}
				<div class="mb-4 p-3 bg-yellow-50 dark:bg-yellow-900/20 border border-yellow-200 dark:border-yellow-800 rounded-lg">
					<p class="text-sm text-yellow-800 dark:text-yellow-200">
						{$_(plaintextAllowed ? 'identities.encryption_unavailable' : 'identities.encryption_retry', {
							values: { detail: encryptionError ? `: ${encryptionError}` : '' }
						})}
					</p>
				</div>
			{/if}
			{#if current.stored === null || !current.opened}
				<div class="mb-4 p-3 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg">
					<p class="text-sm text-red-800 dark:text-red-200">
						{$_(current.stored === null ? 'identities.private_unread_notice' : 'identities.private_locked_notice')}
					</p>
					<div class="mt-2 flex flex-wrap items-center gap-2">
						<Button size="xs" color="alternative" on:click={loadPrivateData} disabled={privateSaving}>
							{$_('identities.try_again')}
						</Button>
						{#if current.stored !== null && !confirmReplace}
							<Button size="xs" color="red" outline on:click={() => (confirmReplace = true)} disabled={privateSaving}>
								{$_('identities.replace_private')}
							</Button>
						{/if}
					</div>
					{#if current.stored !== null && confirmReplace}
						<p class="mt-2 text-sm text-red-800 dark:text-red-200">{$_('identities.replace_confirm')}</p>
						<div class="mt-2 flex items-center gap-2">
							<Button size="xs" color="red" on:click={replacePrivateData} disabled={privateSaving}>
								{$_('identities.replace_confirm_button')}
							</Button>
							<Button size="xs" color="alternative" on:click={() => (confirmReplace = false)} disabled={privateSaving}>
								{$_('buttons.cancel')}
							</Button>
						</div>
					{/if}
				</div>
			{/if}
			<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
				{#each privateDataFields as field}
					<div>
						<Label for="private-{field.key}" class="mb-2">
							{field.label}
						</Label>
						{#if field.type === 'date'}
							<Input id="private-{field.key}" type="date" value={privateData[field.key] || ''} on:input={(e) => { privateData[field.key] = e.currentTarget.value; }} />
						{:else if field.type === 'email'}
							<Input id="private-{field.key}" type="email" value={privateData[field.key] || ''} on:input={(e) => { privateData[field.key] = e.currentTarget.value; }} placeholder="email@example.com" />
						{:else if field.type === 'tel'}
							<Input id="private-{field.key}" type="tel" value={privateData[field.key] || ''} on:input={(e) => { privateData[field.key] = e.currentTarget.value; }} placeholder="+1 234 567 890" />
						{:else if field.type === 'url'}
							<Input id="private-{field.key}" type="url" value={privateData[field.key] || ''} on:input={(e) => { privateData[field.key] = e.currentTarget.value; }} placeholder="https://..." />
						{:else}
							<Input id="private-{field.key}" type="text" value={privateData[field.key] || ''} on:input={(e) => { privateData[field.key] = e.currentTarget.value; }} />
						{/if}
					</div>
				{/each}
			</div>
			{#if privateMessage}
				<p class="mt-3 text-sm {privateMessage.includes('success') ? 'text-green-600' : 'text-red-600'}">{privateMessage}</p>
			{/if}
			<div class="mt-4">
				<Button size="sm" color="alternative" on:click={() => savePrivateData()} disabled={privateSaving || encryptionAvailable === null}>
					{privateSaving ? $_('identities.saving') : $_('buttons.save')}
				</Button>
			</div>
		{/if}
	</Card>

	<!-- Connected Identities -->
	<Card size="xl">
		<Heading tag="h3" class="mb-2 text-xl font-bold dark:text-white">{$_('identities.connected')}</Heading>
		<p class="mb-4 text-sm text-gray-500 dark:text-gray-400">
			{$_('identities.connected_help')}
		</p>
		{#if identitiesLoading}
			<div class="flex justify-center items-center py-8">
				<Spinner size="8" />
			</div>
		{:else if identityProviders.length > 0}
			<div class="grid grid-cols-1 md:grid-cols-2 gap-4">
				{#each identityProviders as provider}
					{#if provider.verified}
						<IdentityCard
							src={imagesPath(provider.logo)}
							title={provider.name}
							description={provider.description}
							status="verified"
						/>
					{:else}
						<a href="/extensions/{provider.extensionName}" class="block">
							<div class="flex flex-col items-center justify-center p-6 border-2 border-dashed border-gray-300 dark:border-gray-600 bg-gray-50 dark:bg-gray-800 hover:border-blue-400 dark:hover:border-blue-500 cursor-pointer transition-colors rounded-lg">
								{#if provider.logo}
									<img src={imagesPath(provider.logo)} alt={provider.name} class="w-24 h-24 object-contain mb-3" />
								{:else}
									<div class="p-3 mb-3 rounded-full bg-blue-100 dark:bg-blue-900">
										<FingerprintOutline class="w-8 h-8 text-blue-600 dark:text-blue-400" />
									</div>
								{/if}
								<Heading tag="h4" class="mb-1 text-lg font-semibold text-gray-900 dark:text-white">{provider.name}</Heading>
								<P class="mb-3 text-sm text-gray-500 dark:text-gray-400 text-center">
									{provider.description}
								</P>
								<Button size="sm" color="blue" class="px-4 py-2">{$_('identities.start_verification')}</Button>
							</div>
						</a>
					{/if}
				{/each}
			</div>
		{:else}
			<div class="text-center py-6">
				<div class="w-12 h-12 mx-auto mb-3 bg-gray-100 dark:bg-gray-700 rounded-full flex items-center justify-center">
					<FingerprintOutline class="w-6 h-6 text-gray-500 dark:text-gray-500" />
				</div>
				<p class="text-gray-500 dark:text-gray-400">
					{$_('identities.no_providers')}
				</p>
			</div>
		{/if}
	</Card>

	<!-- Data Sharing -->
	<Card size="xl">
		<Heading tag="h3" class="mb-2 text-xl font-bold dark:text-white">{$_('identities.data_sharing')}</Heading>
		<p class="mb-4 text-sm text-gray-500 dark:text-gray-400">
			{$_('identities.data_sharing_help')}
		</p>
		{#if !sharingLoaded}
			<div class="flex justify-center items-center py-6">
				<Spinner size="6" />
			</div>
		{:else if encryptionAvailable === null}
			<div class="flex justify-center items-center py-6">
				<Spinner size="6" />
			</div>
		{:else if encryptionAvailable === false}
			<div class="p-3 bg-yellow-50 dark:bg-yellow-900/20 border border-yellow-200 dark:border-yellow-800 rounded-lg">
				<p class="text-sm text-yellow-800 dark:text-yellow-200">
					{$_('identities.sharing_requires_encryption')}
				</p>
			</div>
		{:else if audiences.length === 0}
			<div class="p-3 bg-gray-50 dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg">
				<p class="text-sm text-gray-600 dark:text-gray-300">
					{$_('identities.no_share_audiences')}
				</p>
			</div>
		{:else}
			<ul class="space-y-2">
				{#each audiences as audience (audience.id)}
					<li class="flex items-center justify-between p-3 bg-gray-50 dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg">
						<div>
							<p class="text-sm font-medium text-gray-900 dark:text-white">
								{audience.label}
								{#if audience.type === 'department'}
									<span class="ml-1 text-xs font-normal text-gray-500">{$_('identities.department')}</span>
								{/if}
							</p>
							<p class="text-xs text-gray-500 dark:text-gray-400">
								{#if audienceState[audience.id] === 'partial' && stoppedAudiences[audience.id] && !selectedAudiences[audience.id]}
									{$_('identities.sharing_stops', { values: holdersOf(audience, currentlySharedWith, signedInPrincipal()) })}
								{:else if audienceState[audience.id] === 'partial'}
									{$_('identities.partly_shared', { values: holdersOf(audience, currentlySharedWith, signedInPrincipal()) })}
								{:else}
									{$_('identities.members_gain_access', { values: { count: audience.principals.length } })}
								{/if}
							</p>
						</div>
						<div class="flex items-center gap-3">
							{#if audienceState[audience.id] === 'partial' && !selectedAudiences[audience.id]}
								<Button
									size="xs"
									color="alternative"
									on:click={() => (stoppedAudiences[audience.id] = !stoppedAudiences[audience.id])}
									disabled={sharingSaving || privateSaving}
								>
									{stoppedAudiences[audience.id] ? $_('identities.stop_sharing_undo') : $_('identities.stop_sharing')}
								</Button>
							{/if}
							<Toggle bind:checked={selectedAudiences[audience.id]} disabled={sharingSaving || privateSaving} />
						</div>
					</li>
				{/each}
			</ul>

			<div class="mt-4 flex items-center gap-3">
				<Button size="sm" color="blue" on:click={saveSharingSettings} disabled={sharingSaving || privateSaving}>
					{sharingSaving ? $_('identities.updating') : $_('identities.save_sharing')}
				</Button>
				{#if sharingMessage}
					<span class="text-sm {sharingOk ? 'text-green-600' : 'text-red-600'}">{sharingMessage}</span>
				{/if}
			</div>

			{#if currentlySharedWith.length > 0}
				<div class="mt-3">
					<p class="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-400 mb-1">
						{$_('identities.currently_shared', { values: { count: currentlySharedWith.length } })}
					</p>
					<ul class="space-y-1 max-h-32 overflow-y-auto">
						{#each currentlySharedWith as p}
							<li class="text-xs font-mono text-gray-600 dark:text-gray-300 break-all">{p}</li>
						{/each}
					</ul>
				</div>
			{/if}
		{/if}
	</Card>

</div>
