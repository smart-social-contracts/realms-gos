<!--
	The sign-in step's question: which quarter is yours? The visitor names it, or (`onsearch`) has the browser ask each
	quarter; while it does, this says how far it is and the visitor can still name theirs.
	`naming={false}` shows the progress alone, for a search that asks every quarter anyway.
-->
<script lang="ts" module>
	let instances = 0;
</script>

<script lang="ts">
	import { untrack } from 'svelte';
	import { _ } from 'svelte-i18n';
	import { saveOnDevice } from '$lib/homeQuarter';
	import { quarterSearch, quartersNamed } from '$lib/stores/quarterSearch';
	import { tryQuarter } from '$lib/utils/federatedMembership';
	import { formatQuarterLabel } from '$lib/utils/quarterLabels';

	let {
		naming = true,
		name = '',
		onfound = () => {},
		onsearch
	}: { naming?: boolean; name?: string; onfound?: () => void; onsearch?: () => void } = $props();

	const id = `quarter-search-${++instances}`;
	let typed = $state(untrack(() => name));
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

<div class="w-full text-left" data-testid="quarter-search">
	{#if $quarterSearch.looking}
		<div role="status">
			<p class="text-sm font-medium text-gray-900">{$_('quarter_search.title')}</p>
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
		<p class="mt-1 text-sm text-gray-500">
			{$_('quarter_search.progress', { values: { asked: $quarterSearch.asked, total: $quarterSearch.total } })}
		</p>
		<p class="mt-3 text-sm text-gray-500">{$_('quarter_search.why')}</p>
	{/if}
	{#if naming}
		<form class={$quarterSearch.looking ? 'mt-6' : ''} onsubmit={ask}>
			<label class="block text-sm font-medium text-gray-700" for="{id}-name">
				{$quarterSearch.looking ? $_('quarter_search.know_it') : $_('quarter_search.name_it')}
			</label>
			<div class="mt-2 flex gap-2">
				<input
					id="{id}-name"
					class="min-w-0 flex-1 rounded-lg border border-gray-300 px-3 py-2 text-sm focus:border-primary-600 focus:ring-primary-600"
					list="{id}-names"
					autocomplete="off"
					placeholder={$_('quarter_search.placeholder')}
					bind:value={typed}
					disabled={!!asking}
				/>
				<button
					type="submit"
					class="shrink-0 rounded-lg bg-primary-600 px-4 py-2 text-sm font-medium text-white hover:bg-primary-700 disabled:cursor-not-allowed disabled:opacity-50"
					disabled={!!asking || !typed.trim()}
				>
					{$_('setup.wizard.continue')}
				</button>
			</div>
			<datalist id="{id}-names">
				{#each $quarterSearch.quarters as quarter (quarter.id)}
					<option value={formatQuarterLabel(quarter)}></option>
				{/each}
			</datalist>
			<p class="mt-2 min-h-5 text-sm text-gray-600" aria-live="polite">
				{asking ? $_('quarter_search.asking', { values: { quarter: asking } }) : note}
			</p>
			<label class="mt-2 flex items-center gap-2 text-sm text-gray-700">
				<input
					type="checkbox"
					class="w-5 h-5 rounded border-gray-300 text-gray-900 focus:ring-gray-900"
					bind:checked={$saveOnDevice}
				/>
				{$_('quarter_search.save')}
			</label>
		</form>
	{/if}
	{#if onsearch && !$quarterSearch.looking}
		<div class="mt-6 border-t border-gray-100 pt-5">
			<button
				type="button"
				class="w-full rounded-xl border border-gray-300 px-4 py-3 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-50"
				onclick={onsearch}
				disabled={!!asking}
			>
				{$_('quarter_search.dont_know')}
			</button>
			<p class="mt-2 text-center text-sm text-gray-500">{$_('quarter_search.dont_know_hint')}</p>
		</div>
	{/if}
</div>
