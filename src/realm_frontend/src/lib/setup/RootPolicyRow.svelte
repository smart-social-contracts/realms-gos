<script lang="ts">
	/**
	 * Who decides for the realm after the launch: the root department's policy in the setup review. A codex's decision
	 * is shown, with what it means; otherwise the founder picks one officer or a vote of all members, nothing picked
	 * for them, and a policy set before the wizard (one that is neither) is shown and left alone unless they pick. A
	 * root that votes is decided by the realm's own rule, its threshold and its quorum, whatever the policy names.
	 * Under one officer it says who that officer would be after the launch (the founder sees "you"); when nobody could
	 * fill the root or change how it decides, it says so and offers to launch with an empty root, unticked.
	 */
	import { _ } from 'svelte-i18n';
	import type { SetupRootPolicy } from './types';
	import { ROOT_POLICIES, rootChoiceOf, rootPolicyIsVote, type RootChoice } from './wizardLogic';

	let {
		root,
		choice = $bindable(null),
		thresholdPercent,
		quorumPercent,
		disabled = false,
		founder = '',
		emptyRoot = $bindable(false),
		onpick = () => {}
	}: {
		root: SetupRootPolicy;
		choice?: RootChoice | null;
		thresholdPercent: number | null;
		quorumPercent: number | null;
		disabled?: boolean;
		/** The founder's principal: the officer it names reads "you" for them. */
		founder?: string;
		/** Whether the founder asked to launch with a root nobody could fill or re-decide. */
		emptyRoot?: boolean;
		onpick?: () => void;
	} = $props();

	const rule = $derived(
		thresholdPercent === null
			? $_('setup.wizard.review_root_policy_rule_codex')
			: $_('setup.wizard.review_root_policy_rule', { values: { percent: thresholdPercent } })
	);
	const quorum = $derived(
		quorumPercent === null
			? $_('setup.wizard.review_root_policy_quorum_codex')
			: quorumPercent === 0
				? $_('setup.wizard.review_root_policy_quorum_zero')
				: $_('setup.wizard.review_root_policy_quorum', { values: { percent: quorumPercent } })
	);
	const votes = $derived($_('setup.wizard.review_root_policy_vote_means', { values: { rule, quorum } }));
	const officer = $derived($_('setup.wizard.review_root_policy_officer_means'));
	const otherwise = $derived(root.decided && root.chosen_by !== 'codex' && rootChoiceOf(root.policy) === null);
	// One officer decides after the launch: by the founder's pick (never over a codex's decision), or by the policy set
	const byOne = $derived(
		choice !== null && root.chosen_by !== 'codex'
			? !rootPolicyIsVote(ROOT_POLICIES[choice])
			: root.decided && !rootPolicyIsVote(root.policy)
	);
	const who = $derived(
		root.officer && root.officer === founder ? $_('setup.wizard.review_root_policy_officer_you') : (root.officer ?? '')
	);

	function pick(next: RootChoice) {
		choice = next;
		onpick();
	}
</script>

<li data-testid="review-root-policy">
	<span>{$_('setup.wizard.review_root_policy')}</span>
	{#if root.chosen_by === 'codex' || otherwise}
		<!-- A root that votes is read as the rule that decides it, not the m of n or quorum its policy names. -->
		<strong>{rootPolicyIsVote(root.policy) ? rule : root.shown}</strong>
	{/if}
	{#if root.chosen_by === 'codex'}
		<em data-testid="review-root-policy-meaning">
			{$_('setup.wizard.review_root_policy_from_codex')}
			{rootPolicyIsVote(root.policy) ? votes : officer}
		</em>
	{:else}
		{#if otherwise}
			<em>{$_('setup.wizard.review_root_policy_set_otherwise')}</em>
		{/if}
		<div class="setup-wizard__root-choices" role="radiogroup">
			<label>
				<input
					type="radio"
					name="root-policy"
					value="officer"
					checked={choice === 'officer'}
					{disabled}
					onchange={() => pick('officer')}
				/>
				{$_('setup.wizard.review_root_policy_officer')}
			</label>
			<label>
				<input
					type="radio"
					name="root-policy"
					value="vote"
					checked={choice === 'vote'}
					{disabled}
					onchange={() => pick('vote')}
				/>
				{$_('setup.wizard.review_root_policy_vote')}
			</label>
		</div>
		<em data-testid="review-root-policy-meaning">
			{#if choice === 'officer'}
				{officer}
			{:else if choice === 'vote'}
				{votes}
			{:else if otherwise}
				{rootPolicyIsVote(root.policy) ? votes : officer}
			{:else}
				{$_('setup.wizard.review_root_policy_choose')}
			{/if}
		</em>
	{/if}
	{#if byOne}
		{#if root.officer}
			<p data-testid="review-root-policy-officer">
				{$_('setup.wizard.review_root_policy_officer_is', { values: { who } })}
			</p>
		{:else if root.officer === ''}
			<div class="setup-wizard__empty-root" data-testid="review-root-policy-nobody">
				<p>{$_('setup.wizard.review_root_policy_nobody', { values: { department: root.department } })}</p>
				<label>
					<input type="checkbox" bind:checked={emptyRoot} {disabled} data-testid="review-root-policy-empty-root" />
					{$_('setup.wizard.review_root_policy_empty_root')}
				</label>
				<em>{$_('setup.wizard.review_root_policy_empty_root_means', { values: { department: root.department } })}</em>
			</div>
		{/if}
	{/if}
</li>

<style>
	.setup-wizard__empty-root {
		display: flex;
		flex-direction: column;
		gap: 0.25rem;
		margin: 0.5rem 0;
		padding: 0.5rem 0.75rem;
		border-left: 3px solid #b45309;
		background: #fffbeb;
	}
	.setup-wizard__root-choices {
		display: flex;
		flex-direction: column;
		gap: 0.25rem;
		margin: 0.25rem 0;
	}
</style>
