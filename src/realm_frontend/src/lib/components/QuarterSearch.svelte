<!--
	What the app is doing while it looks for the visitor's quarter, and a way to skip the wait: say which one it is.
	`looking={false}` shows only the question, for a visitor the search did not find.
-->
<script lang="ts" module>
	let instances = 0;
</script>

<script lang="ts">
	import { _ } from 'svelte-i18n';
	import { quarterSearch, quartersNamed } from '$lib/stores/quarterSearch';
	import { tryQuarter } from '$lib/utils/federatedMembership';
	import { formatQuarterLabel } from '$lib/utils/quarterLabels';

	let {
		compact = false,
		looking = true,
		onfound = () => {}
	}: { compact?: boolean; looking?: boolean; onfound?: () => void } = $props();

	const listId = `quarter-names-${++instances}`;
	let typed = $state('');
	let asking = $state('');
	let note = $state('');

	const percent = $derived(
		$quarterSearch.total ? Math.round(($quarterSearch.asked / $quarterSearch.total) * 100) : 0
	);

	async function ask(event: SubmitEvent) {
		event.preventDefault();
		if (asking || !typed.trim()) return;
		const named = quartersNamed(typed, $quarterSearch.quarters);
		if (!named.length) {
			note = $_('quarter_search.no_such', { values: { typed: typed.trim() } });
			return;
		}
		if (named.length > 1) {
			const names = named.slice(0, 4).map(formatQuarterLabel).join(', ');
			note = $_('quarter_search.several', { values: { names: named.length > 4 ? `${names}…` : names } });
			return;
		}
		const quarter = formatQuarterLabel(named[0]);
		note = '';
		asking = quarter;
		const answer = await tryQuarter(named[0]).catch(() => 'unanswered' as const);
		asking = '';
		if (answer === 'member') onfound();
		else if (answer === 'stranger') note = $_('quarter_search.not_there', { values: { quarter } });
		else note = $_('quarter_search.no_answer', { values: { quarter } });
	}
</script>

<div class={compact ? 'w-full px-2 py-3 text-left' : 'mx-auto w-full max-w-sm px-4 text-left'} data-testid="quarter-search">
	{#if looking}
		<div role="status">
			<p class={compact ? 'text-xs font-medium text-gray-700' : 'text-sm font-medium text-gray-900'}>
				{$_('quarter_search.title')}
			</p>
			<div
				class="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-gray-200"
				role="progressbar"
				aria-label={$_('quarter_search.title')}
				aria-valuemin="0"
				aria-valuemax={$quarterSearch.total}
				aria-valuenow={$quarterSearch.asked}
			>
				<div class="h-full rounded-full bg-gray-700 transition-all" style="width: {percent}%"></div>
			</div>
		</div>
		<p class="mt-1 text-xs text-gray-500">
			{$_('quarter_search.progress', { values: { asked: $quarterSearch.asked, total: $quarterSearch.total } })}
		</p>
		{#if !compact}
			<p class="mt-3 text-xs text-gray-500">{$_('quarter_search.why')}</p>
		{/if}
	{/if}
	{#if $quarterSearch.quarters.length > 1}
		<form class={looking ? 'mt-4' : ''} onsubmit={ask}>
			<label class="block text-xs font-medium text-gray-700" for="{listId}-input">{$_('quarter_search.know_it')}</label>
			<div class="mt-1 flex gap-2">
				<input
					id="{listId}-input"
					class="min-w-0 flex-1 rounded-lg border border-gray-300 py-1.5 {compact ? 'px-2 text-xs' : 'px-3 text-sm'}"
					list={listId}
					autocomplete="off"
					placeholder={$_('quarter_search.placeholder')}
					bind:value={typed}
					disabled={!!asking}
				/>
				<button
					type="submit"
					class="rounded-lg border border-gray-300 bg-white py-1.5 {compact ? 'px-2 text-xs' : 'px-3 text-sm'} font-medium text-gray-800 hover:bg-gray-50 disabled:opacity-50"
					disabled={!!asking || !typed.trim()}
				>
					{$_('quarter_search.check')}
				</button>
			</div>
			<datalist id={listId}>
				{#each $quarterSearch.quarters as quarter (quarter.id)}
					<option value={formatQuarterLabel(quarter)}></option>
				{/each}
			</datalist>
			<p class="mt-2 min-h-4 text-xs text-gray-600" aria-live="polite">
				{asking ? $_('quarter_search.asking', { values: { quarter: asking } }) : note}
			</p>
		</form>
	{/if}
</div>
