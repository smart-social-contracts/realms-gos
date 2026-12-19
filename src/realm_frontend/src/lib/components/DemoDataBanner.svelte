<script lang="ts">
	import { browser } from '$app/environment';
	import { _ } from 'svelte-i18n';
	import { isEmbeddedInPortal } from '$lib/portal-bridge.ts';
	import { realmName, testModeDemoNotice } from '$lib/stores/realmInfo';
	import DemoLegalLinks from './DemoLegalLinks.svelte';

	// Shown on every page of a demo realm (one whose demo notice is on: a staging or demo network by default). Its one
	// button hides all of it, but only until the tab is closed (sessionStorage): it is back on the next visit, so it
	// never disappears for good.
	// Inside the portal the portal's own demo banner stands above the realm on every page, so the realm leaves it there
	// rather than show a second one.
	const HIDDEN_KEY = 'demo_data_banner_hidden';
	const embedded = browser && isEmbeddedInPortal();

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

{#if $testModeDemoNotice && !embedded && !hidden}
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
