<script lang="ts">
	import { browser } from '$app/environment';
	import { _ } from 'svelte-i18n';
	import { isEmbeddedInPortal } from '$lib/portal-bridge.ts';
	import { environmentBar } from '$lib/config/environmentBar';
	import { realmName, realmNetwork } from '$lib/stores/realmInfo';
	import DemoLegalLinks from './DemoLegalLinks.svelte';

	// The bar of the realm's environment, on every page: the demo's on the demo, staging's one line on staging, none
	// elsewhere ($lib/config/environmentBar.ts). Its one button hides all of it, but only until the tab is closed
	// (sessionStorage): it is back on the next visit, so it never disappears for good.
	// Inside the portal the portal's own bar stands above the realm on every page, so the realm leaves it there rather
	// than show a second one.
	const HIDDEN_KEY = 'demo_data_banner_hidden';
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

{#if bar === 'staging' && !embedded && !hidden}
	<div
		class="flex items-center gap-3 border-b border-gray-300 bg-gray-100 px-4 py-1 text-sm text-gray-700"
		role="region"
		aria-label={$_('staging_notice.text')}
		data-testid="staging-notice"
	>
		<p class="min-w-0 flex-1 truncate font-semibold">{$_('staging_notice.text')}</p>
		<button
			type="button"
			class="flex-shrink-0 rounded-md border border-gray-300 bg-white px-2 py-0.5 text-xs font-medium hover:bg-gray-200"
			title={$_('demo_data_banner.hide_hint')}
			onclick={hide}
		>
			{$_('demo_data_banner.hide')}
		</button>
	</div>
{:else if bar === 'demo' && !embedded && !hidden}
	<div
		class="flex items-start gap-3 border-b border-amber-300 bg-amber-50 px-4 py-2 text-sm text-amber-950"
		role="region"
		aria-label={$_('demo_data_banner.title')}
		data-testid="demo-data-banner"
	>
		<p class="min-w-0 flex-1">
			<span class="font-semibold">{$_('demo_data_banner.title')}</span>
			{' '}{$_('demo_data_banner.body', { values: { name: $realmName || $_('demo_data_banner.this_realm') } })}
			{' '}<DemoLegalLinks />
		</p>
		<button
			type="button"
			class="flex-shrink-0 rounded-md border border-amber-300 bg-white px-2 py-0.5 text-xs font-medium hover:bg-amber-100"
			title={$_('demo_data_banner.hide_hint')}
			onclick={hide}
		>
			{$_('demo_data_banner.hide')}
		</button>
	</div>
{/if}
