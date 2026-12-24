<script lang="ts">
	/**
	 * Who decides for the realm after the launch: the root department's policy in the setup review. A codex's decision
	 * is shown, with what it means; otherwise the founder picks one officer or a vote of all members, nothing picked
	 * for them, and a policy set before the wizard (one that is neither) is shown and left alone unless they pick.
	 */
	import { _ } from 'svelte-i18n';
	import type { SetupRootPolicy } from './types';
	import {
		OFFICER_SENTENCE,
		rootChoiceOf,
		rootPolicyBlocksLaunch,
		rootPolicyIsVote,
		voteSentence,
		type RootChoice
	} from './wizardLogic';

	let {
		root,
		choice = $bindable(null),
		quorumPercent,
		disabled = false,
		onpick = () => {}
	}: {
		root: SetupRootPolicy;
		choice?: RootChoice | null;
		quorumPercent: number | null;
		disabled?: boolean;
		onpick?: () => void;
	} = $props();

	function pick(next: RootChoice) {
		choice = next;
		onpick();
	}
</script>

<li data-testid="review-root-policy">
	<span>{$_('setup.wizard.review_root_policy', { default: 'Who decides for the realm' })}</span>
	{#if root.chosen_by === 'codex'}
		<strong>{root.shown}</strong>
		<em data-testid="review-root-policy-meaning">
			{$_('setup.wizard.review_root_policy_from_codex', { default: 'Set by the codex.' })}
			{rootPolicyIsVote(root.policy) ? voteSentence(root.shown, quorumPercent) : OFFICER_SENTENCE}
		</em>
	{:else}
		{#if root.decided && rootChoiceOf(root.policy) === null}
			<strong>{root.shown}</strong>
			<em>
				{$_('setup.wizard.review_root_policy_set_otherwise', {
					default: 'Set before the wizard. It stays unless you pick one of the two below.'
				})}
			</em>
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
				{$_('setup.wizard.review_root_policy_officer', { default: 'One officer decides' })}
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
				{$_('setup.wizard.review_root_policy_vote', { default: 'A vote of all members decides' })}
			</label>
		</div>
		<em data-testid="review-root-policy-meaning">
			{#if choice === 'officer'}
				{OFFICER_SENTENCE}
			{:else if choice === 'vote'}
				{voteSentence('a majority of the votes cast', quorumPercent)}
			{:else}
				{rootPolicyBlocksLaunch(root, choice)}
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
