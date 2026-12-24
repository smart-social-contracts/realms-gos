<script lang="ts">
	/**
	 * Who decides for the realm after the launch: the root department's policy in the setup review. A codex's decision
	 * is shown, with what it means; otherwise the founder picks one officer or a vote of all members, nothing picked
	 * for them, and a policy set before the wizard (one that is neither) is shown and left alone unless they pick. A
	 * root that votes is decided by the realm's own rule, its threshold and its quorum, whatever the policy names.
	 */
	import { _ } from 'svelte-i18n';
	import type { SetupRootPolicy } from './types';
	import { rootChoiceOf, rootPolicyIsVote, type RootChoice } from './wizardLogic';

	let {
		root,
		choice = $bindable(null),
		thresholdPercent,
		quorumPercent,
		disabled = false,
		onpick = () => {}
	}: {
		root: SetupRootPolicy;
		choice?: RootChoice | null;
		thresholdPercent: number | null;
		quorumPercent: number | null;
		disabled?: boolean;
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
</li>

<style>
	.setup-wizard__root-choices {
		display: flex;
		flex-direction: column;
		gap: 0.25rem;
		margin: 0.25rem 0;
	}
</style>
