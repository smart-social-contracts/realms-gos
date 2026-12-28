<script lang="ts">
	import { _ } from 'svelte-i18n';
	import { wordsOf, type JoinText } from '$lib/joinText';

	interface Props {
		/** What people accept before they join; undefined until it is read. */
		text: JoinText | undefined;
		failed?: boolean;
		retry: () => void;
		accepted?: boolean;
	}

	let { text, failed = false, retry, accepted = $bindable(false) }: Props = $props();
</script>

{#if failed}
	<p class="text-sm text-red-700 mb-4" role="alert">{$_('join.terms_failed')}</p>
	<button type="button" class="mb-6 text-sm font-medium underline" onclick={retry}>{$_('join.terms_retry')}</button>
{:else if !text}
	<p class="text-sm text-gray-500 mb-6" role="status">{$_('join.terms_loading')}</p>
{:else}
	<!-- In the language it was written in, whatever the page's. -->
	<div lang="en" data-testid="join-text">
		<h2 class="text-2xl font-bold text-gray-900 mb-4">{wordsOf(text, 'title')}</h2>
		{#each text.blocks as block}
			{#if block.kind === 'heading'}
				<h3 class="text-lg font-semibold text-gray-900 mt-6 mb-2">{block.text}</h3>
			{:else if block.kind === 'text'}
				<p class="text-sm text-gray-700 mb-4">{@render line(block.runs)}</p>
			{:else if block.kind === 'box'}
				<label
					class="flex items-center gap-3 p-4 border border-gray-200 rounded-xl cursor-pointer hover:bg-gray-50 transition-colors mb-6"
				>
					<input
						id="join-terms-agree"
						type="checkbox"
						bind:checked={accepted}
						class="w-5 h-5 rounded border-gray-300 text-gray-900 focus:ring-gray-900"
					/>
					<span class="text-sm text-gray-700">{@render line(block.runs)}</span>
				</label>
			{/if}
		{/each}
	</div>
{/if}

<!-- A new tab: an embedded realm would otherwise open the page inside the portal's frame. -->
{#snippet line(runs: import('$lib/joinText').Run[])}
	{#each runs as run}{#if run.href}<a
				class="underline"
				class:font-semibold={run.bold}
				href={run.href}
				target="_blank"
				rel="noopener noreferrer">{run.text}</a
			>{:else}<span class:font-semibold={run.bold}>{run.text}</span>{/if}{/each}
{/snippet}
