<script lang="ts">
	import { onMount, onDestroy, tick } from 'svelte';
	import { goto } from '$app/navigation';
	import { browser } from '$app/environment';
	import { Alert } from 'flowbite-svelte';
	import { quarterBackend } from '$lib/canisters';
	import type { Reply } from '$lib/realm';
	import { getFileRegistryCanisterIds } from '$lib/file-registry-client';
	import { canisterId as backendCanisterId } from '$lib/declarations/realm_backend';
	import { principal, isAuthenticated } from '$lib/stores/auth';
	import { userProfiles } from '$lib/stores/profiles';
	import { realmInfo } from '$lib/stores/realmInfo';
	import { notifications, unreadCount, loadNotifications, markAsRead } from '$lib/stores/notifications';
	import { _, locale } from 'svelte-i18n';
	import { get, readable } from 'svelte/store';
	import { CONFIG } from '$lib/config.js';
	import { cn } from '$lib/theme/utilities';
	import {
		mountExtension,
		mountSandboxedExtension,
		type MountResult,
		type SandboxMountResult
	} from '$lib/extension-loader';
	import { inPageVerdict, vouchedExtensions } from '$lib/extension-in-page';
	import { declaredCalls } from '$lib/extension-declared';
	import { appPagePath } from '$lib/extension-navigation';
	import { loadExtensionTranslation } from '$lib/i18n';
	import { createMarketplaceExtensionBackend } from '$lib/marketplace-extension-backend';
	import { assistantAvailable } from '$lib/host-bridge';
	import { isEmbeddedInPortal } from '$lib/portal-bridge.ts';
	import {
		callRealmExtension,
		extensionBackend,
		extensionResult,
		type RealmExtensionContext
	} from '$lib/realm-extension-sdk';
	import {
		getExtensionManifestWithRetry,
		getInstalledExtensionVersion
	} from '$lib/utils/extension-manifest';
	import { resolveExtensionMountMode } from '$lib/utils/extension-runtime-mode';
	import { requestBridgeModal, showBridgeNotify } from '$lib/stores/bridge-modal';
	import type { HostRealmInfo, HostState } from '@realmsgos/extension-bridge';
	import { readPrimaryCssVariables } from '$lib/theme/brandingPrimary';
	import {
		deriveMySharingVetKey,
		unwrapDek,
		aesGcmDecryptWithDek,
		buildSharePlan,
		grantScopeData,
		decryptScopeData
	} from '$lib/crypto/sharing';
	import AccessDenied from '$lib/components/AccessDenied.svelte';
	import MonacoEditor from '$lib/components/MonacoEditor.svelte';
	import MonacoDiffEditor from '$lib/components/MonacoDiffEditor.svelte';
	import { loadMonaco } from '$lib/load-monaco';
	import { parseAccessError, AccessDeniedError, formatDelegationExpiredError } from '$lib/utils/errors';
	import { sidebarConfig } from '$lib/stores/sidebar';
	import { extensionLoadingMessage } from '$lib/utils/breadcrumb';
	import { createHostContext } from '$lib/host-bridge';
	import { settleAuthSession } from '$lib/auth';
	import { waitingForPortal } from '$lib/stores/quarterSearch';

	export let extensionId: string;

	const FULL_BLEED_EXTENSIONS = new Set(['codex_viewer', 'zone_selector', 'land_registry']);

	let mountPoint: HTMLDivElement | undefined;
	let settling = false;
	let status: 'loading' | 'ready' | 'error' | 'access_denied' | 'sdk_mismatch' = 'loading';
	let errorMsg = '';
	let errorRetryable = false;
	let accessDeniedOperation = '';
	let mounted: MountResult | SandboxMountResult | void;
	let sandboxed = false;
	let runtimeDenied: { operation: string; message: string } | null = null;

	function readHostTheme(): 'light' | 'dark' {
		if (!browser) return 'light';
		return document.documentElement.classList.contains('dark') ? 'dark' : 'light';
	}

	function realmInfoSnapshot(): HostRealmInfo {
		const info = get(realmInfo);
		return {
			name: info.name,
			welcomeMessage: info.welcomeMessage,
			manifesto: info.manifesto,
			isQuarter: info.isQuarter,
			parentRealmCanisterId: info.parentRealmCanisterId,
			logoUrl: info.logoUrl || undefined,
			backgroundImageUrl: info.backgroundImageUrl || undefined,
			primaryColor: info.primaryColor || undefined
		};
	}

	function buildSandboxHostState(): HostState {
		return {
			principal: get(principal) as string,
			locale: get(locale) || 'en',
			theme: readHostTheme(),
			realmInfo: realmInfoSnapshot(),
			cssVariables: readPrimaryCssVariables()
		};
	}

	function subscribeSandboxHostState(onChange: (state: HostState) => void): () => void {
		const unsubs = [
			principal.subscribe(() => onChange(buildSandboxHostState())),
			realmInfo.subscribe(() => onChange(buildSandboxHostState())),
			locale.subscribe(() => onChange(buildSandboxHostState()))
		];

		if (browser) {
			const onDark = (event: Event) => {
				const detail = (event as CustomEvent<boolean>).detail;
				onChange({ ...buildSandboxHostState(), theme: detail ? 'dark' : 'light' });
			};
			document.addEventListener('dark', onDark);
			unsubs.push(() => document.removeEventListener('dark', onDark));

			const observer = new MutationObserver(() => onChange(buildSandboxHostState()));
			observer.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
			unsubs.push(() => observer.disconnect());
		}

		onChange(buildSandboxHostState());
		return () => unsubs.forEach((u) => u());
	}

	// The realm does not report its file registry, or its marketplace here: the registry is this build's.
	const infraConfig: { fileRegistryCanisterId?: string; marketplaceCanisterId?: string } = {
		fileRegistryCanisterId: getFileRegistryCanisterIds()[0] ?? ''
	};

	/** An extension's `navigate`: to a page of the app only (extension-navigation.ts), in the page or sandboxed. */
	async function navigateToAppPage(path: string) {
		const target = appPagePath(path, window.location.origin);
		if (!target) {
			console.warn('[extension] navigate dropped, not a page of the app:', path);
			return;
		}
		await goto(target);
	}

	async function buildContext(id: string, version: string): Promise<RealmExtensionContext> {
		const declared = new Set(((await getExtensionManifestWithRetry(id))?.operations as string[]) ?? []);
		const { operation, declaring, refusal } = declaredCalls(id, declared);

		let backend: unknown = extensionBackend(id, operation(true), operation(false));
		let marketplaceAdapter: Awaited<ReturnType<typeof createMarketplaceExtensionBackend>> | null =
			null;
		if (
			(id === 'market_place' || id === 'package_manager') &&
			infraConfig.marketplaceCanisterId
		) {
			marketplaceAdapter = await createMarketplaceExtensionBackend(
				infraConfig.marketplaceCanisterId,
				infraConfig.fileRegistryCanisterId ?? ''
			).catch(() => null);
		}
		if (id === 'market_place' && marketplaceAdapter) {
			backend = marketplaceAdapter;
		}

		async function callExtension(fn: string, args: Record<string, unknown> = {}): Promise<unknown> {
			let reply: Reply;
			try {
				reply = await callRealmExtension(id, fn, args);
			} catch (e) {
				const friendly = formatDelegationExpiredError(e);
				if (friendly) throw new Error(friendly);
				throw e;
			}
			if (!reply.ok) {
				const denied = parseAccessError(reply);
				if (denied) {
					runtimeDenied = denied;
					throw new AccessDeniedError(denied);
				}
				throw new Error(reply.error);
			}
			return extensionResult(reply);
		}
		const callSync = callExtension;
		const callAsync = callExtension;
		const readsNotifications = declared.has('notification_list');

		return {
			...createHostContext(),
			extensionId: id,
			version,
			backend,
			marketplace: marketplaceAdapter,
			read: operation(true),
			run: operation(false),
			callSync,
			callAsync,
			principal,
			isAuthenticated,
			userProfiles,
			realmInfo,
			config: {
				...CONFIG,
				canisterId: backendCanisterId?.toString?.() ?? '',
				aiAssistantEnabled: assistantAvailable({
					realmEnabled: get(realmInfo).aiAssistantEnabled !== false,
					embeddedInPortal: isEmbeddedInPortal()
				}),
				...infraConfig
			},
			navigate: navigateToAppPage,
			notify: (level, message) => {
				void showBridgeNotify(level, message, id);
			},
			openModal: (payload) =>
				requestBridgeModal({
					from: id,
					title: payload.title,
					body: payload.body,
					actions: payload.actions,
				}),
			t: _,
			locale,
			// The member's notifications, and the realm's key helpers below, reach operations too: only declared ones.
			notifications: {
				items: readsNotifications ? notifications : readable([]),
				unreadCount: readsNotifications ? unreadCount : readable(0),
				load: declaring(['notification_list'], loadNotifications),
				markAsRead: declaring(['notification_read'], markAsRead)
			},
			theme: { cn },
			crypto: {
				decryptWithEnvelope: declaring(['crypto_public_key', 'crypto_derive_key'], async (
					wrappedDekHex: string,
					ciphertext: string
				): Promise<Record<string, string> | null> => {
					if (!wrappedDekHex || !ciphertext) return null;
					try {
						const me = get(principal) as string;
						const { vetKey } = await deriveMySharingVetKey(quarterBackend, me);
						const dek = unwrapDek(vetKey, wrappedDekHex);
						const plaintext = await aesGcmDecryptWithDek(dek, ciphertext);
						return JSON.parse(plaintext);
					} catch (e) {
						console.warn('[ctx.crypto] decryptWithEnvelope failed:', e);
						return null;
					}
				}),
				encryptForRecipients: declaring(['crypto_public_key'], (recipients: string[], data: unknown) =>
					buildSharePlan(quarterBackend, recipients, data)
				),
				grantScope: declaring(
					['crypto_grant'],
					async (
						scope: string,
						wrappedDeks: Record<string, string>,
						opts?: { previousRecipients?: string[]; keep?: string[] }
					) => {
						// Earlier recipients left out are revoked: that is crypto_revoke.
						if (opts?.previousRecipients?.length && !declared.has('crypto_revoke')) {
							throw new Error(refusal('crypto_revoke'));
						}
						return grantScopeData(quarterBackend, scope, wrappedDeks, opts);
					}
				),
				decryptScope: declaring(
					['crypto_envelope', 'crypto_public_key', 'crypto_derive_key'],
					(scope: string, ciphertext: string) =>
						decryptScopeData(quarterBackend, scope, get(principal) as string, ciphertext)
				)
			},
			ui: {
				AccessDenied,
				MonacoEditor,
				MonacoDiffEditor,
				loadMonaco,
				accessDeniedOperation: (error: unknown) => {
					if (error instanceof AccessDeniedError) return error.operation;
					const e = error as { name?: string; operation?: string };
					return e?.name === 'AccessDeniedError' ? (e.operation ?? null) : null;
				}
			}
		};
	}

	function cleanupMounted() {
		if (mounted && typeof (mounted as MountResult)?.unmount === 'function') {
			try {
				(mounted as MountResult).unmount!();
			} catch (e) {
				console.warn('unmount error', e);
			}
		}
		mounted = undefined;
		sandboxed = false;
		if (mountPoint) {
			mountPoint.innerHTML = '';
		}
	}

	async function ensureMountPoint(): Promise<HTMLDivElement> {
		await tick();
		if (mountPoint) return mountPoint;
		await tick();
		if (mountPoint) return mountPoint;
		throw new Error('mount point not ready');
	}

	async function settleSession(): Promise<void> {
		settling = true;
		try {
			await settleAuthSession();
		} finally {
			settling = false;
		}
	}

	async function loadRuntimeExtension(id: string, freshManifests = false): Promise<void> {
		cleanupMounted();
		status = 'loading';
		errorMsg = '';
		errorRetryable = false;
		runtimeDenied = null;
		let version: string | undefined;

		try {
			// A deep link mounts before the portal session is restored: the manifest read would be anonymous.
			await settleSession();
			// The layout may leave for the sign-in step, to ask which quarter is the visitor's.
			await tick();
			if (destroyed) return;
			let manifest: Awaited<ReturnType<typeof getExtensionManifestWithRetry>>;
			[version, manifest] = await Promise.all([
				getInstalledExtensionVersion(id, { fresh: freshManifests }),
				getExtensionManifestWithRetry(id)
			]);

			const inPage =
				manifest && manifest.runtime !== 'sandboxed'
					? inPageVerdict({ id, version: manifest.version, digest: manifest.digest }, await vouchedExtensions())
					: 'vouched';
			const mountMode = resolveExtensionMountMode(version, manifest, inPage);
			if (mountMode.kind === 'not_installed') {
				status = 'error';
				errorMsg = `Extension '${id}' is not installed on this realm_backend.`;
				return;
			}
			if (mountMode.kind === 'manifest_unavailable') {
				status = 'error';
				errorMsg = `Extension manifest unavailable for '${id}'. Please retry.`;
				errorRetryable = true;
				return;
			}
			if (mountMode.kind === 'not_in_release' || mountMode.kind === 'no_checksum') {
				status = 'error';
				errorMsg = get(_)(`extension_runtime.${mountMode.kind}`);
				return;
			}

			const mountEl = await ensureMountPoint();

			console.debug(`[extension] Loading ${id}@${version}...`);

			await loadExtensionTranslation(id, version, get(locale) || 'en');

			if (mountMode.kind === 'sandboxed') {
				sandboxed = true;
				const ctx = await buildContext(id, version);
				mounted = await mountSandboxedExtension(id, version, mountEl, {
					manifest: {
						sdk_version: manifest?.sdk_version as string | undefined,
						capabilities: manifest?.capabilities as string[] | undefined,
						entry_access: manifest?.entry_access as
							| { functions?: Record<string, string> }
							| undefined,
						operations: manifest?.operations
					},
					callSync: ctx.callSync,
					callAsync: ctx.callAsync,
					navigate: ctx.navigate,
					getHostState: buildSandboxHostState,
					subscribeHostState: subscribeSandboxHostState,
					onHandshakeFailed: (reason) => {
						cleanupMounted();
						if (String(reason).includes('SDK version mismatch')) {
							status = 'sdk_mismatch';
							errorMsg = reason;
						} else {
							status = 'error';
							errorMsg = reason;
						}
					}
				});
				await (mounted as SandboxMountResult).ready;
				console.debug(`[extension] Sandboxed bridge ready ${id}@${version}`);
			} else {
				const ctx = await buildContext(id, version);
				mounted = await mountExtension(id, version, mountEl, ctx);
				console.debug(`[extension] Mounted ${id}@${version}`);
			}
			status = 'ready';
		} catch (e: any) {
			cleanupMounted();
			// The page moved on while this load was in flight (e.g. setup leaving for the dashboard).
			if (destroyed) return;
			const denied =
				e instanceof AccessDeniedError ? { operation: e.operation } : parseAccessError(e);
			if (denied) {
				status = 'access_denied';
				accessDeniedOperation = denied.operation;
			} else if (String(e?.message ?? e).includes('SDK version mismatch')) {
				status = 'sdk_mismatch';
				errorMsg = String(e?.message ?? e);
			} else if (
				!freshManifests &&
				version !== (await getInstalledExtensionVersion(id, { fresh: true }).catch(() => version))
			) {
				// Version came from the session manifest cache and the extension was
				// upgraded since (new bundle path): retry once with fresh manifests.
				console.warn('Extension load failed on a stale version; retrying:', e);
				return loadRuntimeExtension(id, true);
			} else {
				console.error('Extension load failed:', e);
				status = 'error';
				errorMsg = String(e?.message ?? e);
			}
		}
	}

	$: loadingMessage = extensionId
		? extensionLoadingMessage(extensionId, $sidebarConfig)
		: 'Loading...';

	$: extensionHostClass = FULL_BLEED_EXTENSIONS.has(extensionId)
		? 'extension-host-fullbleed'
		: 'w-full min-w-0';

	let lastLoadedId: string | undefined;
	$: if (browser && extensionId && extensionId !== lastLoadedId && mountPoint) {
		lastLoadedId = extensionId;
		loadRuntimeExtension(extensionId);
	}

	onMount(() => {
		if (extensionId && mountPoint) {
			lastLoadedId = extensionId;
			loadRuntimeExtension(extensionId);
		}
	});

	let destroyed = false;
	onDestroy(() => {
		destroyed = true;
		cleanupMounted();
	});
</script>

<div class="{extensionHostClass} {status === 'loading' ? 'extension-host-loading' : ''}">
	{#if status === 'loading'}
		<div class="extension-loading flex items-center justify-center gap-2 text-gray-500" role="status">
			<svg
				class="animate-spin h-5 w-5 text-gray-500"
				xmlns="http://www.w3.org/2000/svg"
				fill="none"
				viewBox="0 0 24 24"
			>
				<circle
					class="opacity-25"
					cx="12"
					cy="12"
					r="10"
					stroke="currentColor"
					stroke-width="4"
				></circle>
				<path
					class="opacity-75"
					fill="currentColor"
					d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
				></path>
			</svg>
			<span class="text-sm">{settling && $waitingForPortal ? $_('quarter_search.waiting_for_portal') : loadingMessage}</span>
		</div>
	{:else if status === 'access_denied'}
		<AccessDenied operation={accessDeniedOperation} onRetry={() => loadRuntimeExtension(extensionId)} />
	{:else if status === 'ready' && runtimeDenied}
		<AccessDenied
			operation={runtimeDenied.operation}
			message={runtimeDenied.message}
			onRetry={() => loadRuntimeExtension(extensionId)}
		/>
	{:else if status === 'sdk_mismatch'}
		<Alert color="red" class="mb-4">
			<div class="font-semibold">Extension SDK version mismatch</div>
			<div class="text-sm mt-1">{errorMsg}</div>
			<div class="text-sm mt-2 text-gray-600 dark:text-gray-400">
				This sandboxed extension requires a bridge protocol version incompatible with the host.
				Update the extension or contact the publisher.
			</div>
		</Alert>
	{:else if status === 'error'}
		<Alert color="red" class="mb-4">
			<div class="font-semibold">Failed to load extension '{extensionId}'</div>
			<div class="text-sm mt-1">{errorMsg}</div>
			{#if errorRetryable}
				<button
					type="button"
					class="mt-3 text-sm font-medium text-red-800 underline dark:text-red-200"
					onclick={() => loadRuntimeExtension(extensionId)}
				>
					Retry
				</button>
			{/if}
		</Alert>
	{/if}

	<div
		bind:this={mountPoint}
		data-extension-id={extensionId}
		class="extension-mount-point"
		class:hidden={!!runtimeDenied}
	></div>
</div>


<style>
	.extension-host-loading {
		position: relative;
		min-height: 16rem;
	}

	.extension-host-fullbleed.extension-host-loading {
		min-height: 0;
	}

	.extension-loading {
		position: absolute;
		inset: 0;
		z-index: 2;
	}

	.extension-host-fullbleed {
		flex: 1;
		height: 100%;
		min-height: 0;
		display: flex;
		flex-direction: column;
		overflow: hidden;
	}

	.extension-host-fullbleed :global(.extension-mount-point) {
		flex: 1;
		min-height: 0;
		display: flex;
		flex-direction: column;
		overflow: hidden;
	}

	.extension-mount-point {
		position: relative;
		z-index: 1;
		pointer-events: auto;
	}

	.extension-mount-point :global(iframe) {
		position: relative;
		z-index: 1;
		pointer-events: auto;
	}

	.extension-mount-point.hidden,
	.extension-host-fullbleed :global(.extension-mount-point.hidden) {
		display: none !important;
	}

	:global(.extension-mount-point svg[role='status']),
	:global(.extension-mount-point svg.animate-spin),
	:global(.extension-mount-point svg[class*='animate-spin']) {
		max-width: 3rem !important;
		max-height: 3rem !important;
		width: auto !important;
		height: auto !important;
	}
</style>
