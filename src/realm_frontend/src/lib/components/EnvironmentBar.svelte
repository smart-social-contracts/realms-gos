<script lang="ts">
	import { browser } from '$app/environment';
	import { _ } from 'svelte-i18n';
	import { isEmbeddedInPortal } from '$lib/portal-bridge.ts';
	import { environmentBar } from '$lib/config/environmentBar';
	import { realmName, realmNetwork } from '$lib/stores/realmInfo';
	import DemoLegalLinks from './DemoLegalLinks.svelte';

	// The bar at the top of every page, the same as the portal's (gos-as-a-service, EnvironmentBar.svelte): a word for the
	// environment and a message, on the demo and on staging ($lib/config/environmentBar.ts). Hide lasts until the tab is
	// closed (sessionStorage). Inside the portal the portal's own bar stands above the realm, so the realm shows none.
	const HIDDEN_KEY = 'environment_bar_hidden';
	const embedded = browser && isEmbeddedInPortal();

	const bar = $derived(environmentBar($realmNetwork));
	let hidden = $state(browser && readHidden());

	// Reading sessionStorage throws where site data is blocked: the banner then stays, or goes for this page only.
	function readHidden(): boolean {
		try {
			return sessionStorage.getItem(HIDDEN_KEY) === '1';
		} catch {
			return false;
		}
	}

	function hide() {
		hidden = true;
		try {
			sessionStorage.setItem(HIDDEN_KEY, '1');
		} catch {
			/* hidden for this page only */
		}
	}
</script>

{#if bar && !embedded && !hidden}
	<div
		class="flex items-center gap-3 border-b border-gray-300 bg-gray-100 px-4 py-1 text-[0.8125rem] leading-snug text-gray-700"
		role="region"
		aria-label={$_(`environment_bar.${bar}.label`)}
		data-testid="environment-bar"
		data-bar={bar}
	>
		<p class="min-w-0 flex-1">
			<strong class="text-gray-900">{$_(`environment_bar.${bar}.label`)}</strong> ·
			<strong class="text-gray-900">{$_('environment_bar.caution')}</strong>
			{$_(`environment_bar.${bar}.message`, { values: { name: $realmName || $_('environment_bar.this_realm') } })}
			{#if bar === 'demo'}{' '}<DemoLegalLinks />{/if}
		</p>
		<button
			type="button"
			class="flex-shrink-0 rounded-md border border-gray-300 bg-white px-2 text-xs font-medium hover:bg-gray-200"
			title={$_('environment_bar.hide_hint')}
			onclick={hide}
		>
			{$_('environment_bar.hide')}
		</button>
	</div>
{/if}
