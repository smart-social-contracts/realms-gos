<script lang="ts">
	import { _ } from 'svelte-i18n';
	import { CUSTOM_TOKEN_ID, type SharedTokenOption } from '$lib/setup/sharedTokens';
	import { isTokenChoiceSelectable } from '$lib/config/hostTestFlags';

	interface Props {
		/** The realm's token catalog (`token_catalog`). */
		options: SharedTokenOption[];
		selectedId: string;
		monetaryDisabled?: boolean;
		name?: string;
		onSelect: (id: string) => void;
	}

	let { options, selectedId, monetaryDisabled = false, name = 'token', onSelect }: Props = $props();

	const test = $derived(options.filter((token) => !token.monetary));
	const real = $derived(options.filter((token) => token.monetary));
	const open = $derived(options.filter((token) => isTokenChoiceSelectable(token, monetaryDisabled)));
	const noRealMoney = $derived(real.length > 0 && !real.some((token) => open.includes(token)));
</script>

{#snippet card(id: string, title: string, description: string, selectable: boolean)}
	<label
		class="setup-wizard__codex-card setup-wizard__codex-card--compact"
		class:setup-wizard__codex-card--selected={selectedId === id}
		class:setup-wizard__codex-card--disabled={!selectable}
	>
		<input
			type="radio"
			{name}
			value={id}
			checked={selectedId === id}
			disabled={!selectable}
			onchange={() => onSelect(id)}
		/>
		<div class="setup-wizard__codex-card-body">
			<strong>{title}</strong>
			<p class="setup-wizard__codex-description text-sm text-gray-600">{description}</p>
		</div>
	</label>
{/snippet}

<div class="setup-wizard__codex-list">
	{#if test.length}
		<h3>{$_('setup.wizard.token_test_title')}</h3>
		{#each test as token (token.id)}
			{@render card(
				token.id,
				`${token.name} (${token.symbol})`,
				$_('setup.wizard.token_test_help'),
				open.includes(token)
			)}
		{/each}
	{/if}
	{#if real.length}
		<h3>{$_(noRealMoney ? 'setup.wizard.token_real_unavailable' : 'setup.wizard.token_real_title')}</h3>
		{#each real as token (token.id)}
			{@render card(token.id, token.name, token.description, open.includes(token))}
		{/each}
	{/if}
	<h3>{$_('setup.wizard.token_own_title')}</h3>
	{@render card(CUSTOM_TOKEN_ID, $_('setup.wizard.token_custom'), $_('setup.wizard.token_custom_help'), true)}
	{#if noRealMoney}
		<p class="text-sm text-amber-700" role="note">{$_('setup.wizard.token_own_warning')}</p>
	{/if}
</div>

<style>
	.setup-wizard__codex-list {
		display: grid;
		gap: 0.75rem;
	}

	h3 {
		margin: 0.5rem 0 0;
		font-size: 0.875rem;
		font-weight: 600;
		color: #475569;
	}

	.setup-wizard__codex-card {
		display: flex;
		flex-direction: row;
		gap: 0.85rem;
		align-items: flex-start;
		border: 1px solid #e2e8f0;
		border-radius: 0.75rem;
		padding: 0.85rem 1rem;
		cursor: pointer;
		background: #ffffff;
	}

	.setup-wizard__codex-card--selected {
		border-color: #0b1120;
		background: #f8fafc;
	}

	.setup-wizard__codex-card--disabled {
		opacity: 0.65;
		cursor: not-allowed;
		background: #f3f4f6;
	}

	.setup-wizard__codex-card input {
		margin-top: 0.2rem;
	}

	.setup-wizard__codex-description {
		margin: 0.25rem 0 0;
	}
</style>
