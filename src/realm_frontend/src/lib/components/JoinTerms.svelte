<script lang="ts">
	import { _ } from 'svelte-i18n';
	import { deployedPortal } from '$lib/portal-origins.js';

	interface Props {
		/** The realm's name. */
		name: string;
		/** The realm's own terms: '' when it has written none, null until they are read. */
		terms: string | null;
		accepted?: boolean;
		checkboxId?: string;
	}

	let { name, terms, accepted = $bindable(false), checkboxId = 'join-terms-agree' }: Props = $props();

	// A realm deployed without a portal may name its own page.
	const platform = deployedPortal() === window.location.origin ? '' : deployedPortal();
	const title = $derived($_('join.terms_title', { values: { name } }));
</script>

<h2 class="text-2xl font-bold text-gray-900 mb-4">{title}</h2>

{#if terms === null}
	<p class="text-sm text-gray-500 mb-6" role="status">{$_('join.terms_loading')}</p>
{:else}
	{#if terms}
		<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
		<div
			class="max-h-72 overflow-y-auto whitespace-pre-wrap break-words p-4 mb-4 bg-gray-50 border border-gray-200 rounded-lg text-sm text-gray-700"
			role="region"
			aria-label={title}
			tabindex="0"
			data-testid="join-realm-terms"
		>{terms}</div>
	{:else}
		<p class="text-sm text-gray-700 mb-4">{$_('join.terms_none', { values: { name } })}</p>
	{/if}

	<p class="text-sm text-gray-700 mb-4">{$_('join.terms_data')}</p>

	{#if platform}
		<p class="text-sm text-gray-500 mb-4">
			{$_('join.terms_platform', { values: { name } })}
			<a class="underline" href={`${platform}/terms`} target="_blank" rel="noopener noreferrer">{$_('join.terms_platform_terms')}</a>
			·
			<a class="underline" href={`${platform}/privacy`} target="_blank" rel="noopener noreferrer">{$_('join.terms_platform_privacy')}</a>
		</p>
	{/if}

	<label
		class="flex items-center gap-3 p-4 border border-gray-200 rounded-xl cursor-pointer hover:bg-gray-50 transition-colors mb-6"
		for={checkboxId}
	>
		<input
			id={checkboxId}
			type="checkbox"
			bind:checked={accepted}
			class="w-5 h-5 rounded border-gray-300 text-gray-900 focus:ring-gray-900"
		/>
		<span class="text-sm font-medium text-gray-700">
			{$_(terms ? 'join.terms_agree' : 'join.terms_read', { values: { name } })}
		</span>
	</label>
{/if}
