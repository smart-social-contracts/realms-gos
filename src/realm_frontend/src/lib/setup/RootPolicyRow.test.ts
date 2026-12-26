// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { bootI18n } from '$lib/i18n/boot';
import RootPolicyRow from './RootPolicyRow.svelte';
import type { SetupRootPolicy } from './types';

beforeEach(() => bootI18n());
afterEach(() => cleanup());

const undecided: SetupRootPolicy = {
	department: 'Administration',
	policy: { m: 1, n: 1, quorum: 0, veto: [] },
	decided: false,
	chosen_by: '',
	shown: '1 of 1'
};
const meaning = () => screen.getByTestId('review-root-policy-meaning').textContent ?? '';
const radio = (value: string) => screen.getByDisplayValue(value) as HTMLInputElement;

describe('who decides for the realm, in the setup review', () => {
	it('says who the officer would be, "you" for the founder, and another by principal', async () => {
		const { unmount } = render(RootPolicyRow, {
			root: { ...undecided, officer: 'founder-p' },
			thresholdPercent: 50,
			quorumPercent: 20,
			founder: 'founder-p'
		});
		await fireEvent.click(radio('officer'));
		expect(screen.getByTestId('review-root-policy-officer').textContent).toContain('The officer: you.');
		expect(screen.queryByTestId('review-root-policy-nobody')).toBeNull();
		unmount();
		render(RootPolicyRow, { root: { ...undecided, officer: 'alice-p' }, thresholdPercent: 50, quorumPercent: 20, founder: 'founder-p' });
		await fireEvent.click(radio('officer'));
		expect(screen.getByTestId('review-root-policy-officer').textContent).toContain('The officer: alice-p.');
	});

	it('warns when nobody could be the officer, in what an empty root means, and offers it unticked', async () => {
		render(RootPolicyRow, { root: { ...undecided, officer: '' }, thresholdPercent: 50, quorumPercent: 20 });
		await fireEvent.click(radio('officer'));
		const warning = screen.getByTestId('review-root-policy-nobody').textContent ?? '';
		expect(warning).toContain('Nobody could be that officer after the launch');
		expect(warning).toContain('no single officer could fill Administration or change how it decides');
		expect(warning).toContain('only a vote of all members could, or a controller of the canister, if there is one');
		const box = screen.getByTestId('review-root-policy-empty-root') as HTMLInputElement;
		expect(box.checked).toBe(false);
		await fireEvent.click(box);
		expect(box.checked).toBe(true);
	});

	it('says nothing of an officer to a realm that does not report one', async () => {
		render(RootPolicyRow, { root: undecided, thresholdPercent: 50, quorumPercent: 20 });
		await fireEvent.click(radio('officer'));
		expect(screen.queryByTestId('review-root-policy-officer')).toBeNull();
		expect(screen.queryByTestId('review-root-policy-nobody')).toBeNull();
	});

	it('names no officer and offers no empty root under a vote', async () => {
		render(RootPolicyRow, { root: { ...undecided, officer: '' }, thresholdPercent: 50, quorumPercent: 20 });
		await fireEvent.click(radio('vote'));
		expect(screen.queryByTestId('review-root-policy-officer')).toBeNull();
		expect(screen.queryByTestId('review-root-policy-nobody')).toBeNull();
	});

	it('picks nothing for the founder and says why the launch waits', () => {
		render(RootPolicyRow, { root: undecided, thresholdPercent: 50, quorumPercent: 20 });
		expect(radio('officer').checked).toBe(false);
		expect(radio('vote').checked).toBe(false);
		expect(meaning()).toContain('Choose who decides for the realm after the launch');
	});

	it('says what each choice means, the vote with the quorum root votes use', async () => {
		let picked = 0;
		render(RootPolicyRow, { root: undecided, thresholdPercent: 50, quorumPercent: 20, onpick: () => (picked += 1) });
		await fireEvent.click(radio('vote'));
		expect(meaning()).toContain('are votes of all members: more than 50 % of the votes cast; at least 20 % of all members');
		await fireEvent.click(radio('officer'));
		expect(meaning()).toContain('one officer who holds a permission acts alone for the whole realm, its money included');
		expect(picked).toBe(2);
	});

	it('tells the founder plainly when a single vote can decide for everybody', async () => {
		render(RootPolicyRow, { root: undecided, thresholdPercent: 50, quorumPercent: 0 });
		await fireEvent.click(radio('vote'));
		expect(meaning()).toContain('with a quorum of 0, a single vote can decide for everybody');
	});

	it("shows a codex's decision in words, with what it means, and asks nothing", () => {
		const byCodex: SetupRootPolicy = {
			...undecided,
			policy: { m: 1, n: 1, threshold_of: 'cast' },
			decided: true,
			chosen_by: 'codex',
			shown: 'a majority of the votes cast'
		};
		render(RootPolicyRow, { root: byCodex, thresholdPercent: 50, quorumPercent: 20 });
		expect(screen.queryByDisplayValue('officer')).toBeNull();
		expect(meaning()).toContain('Set by the codex.');
		expect(meaning()).toContain('are votes of all members: more than 50 % of the votes cast; at least 20 %');
	});

	it('shows a policy set before the wizard and leaves it to the founder to replace', () => {
		const twoOfThree: SetupRootPolicy = {
			...undecided,
			policy: { m: 2, n: 3 },
			decided: true,
			chosen_by: 'governance',
			shown: '2 of 3'
		};
		render(RootPolicyRow, { root: twoOfThree, thresholdPercent: 66.7, quorumPercent: 20 });
		// a root that votes is decided by the realm's own rule, not by the 2 of 3 its policy names
		expect(screen.getByTestId('review-root-policy').textContent).toContain('more than 66.7 % of the votes cast');
		expect(screen.getByTestId('review-root-policy').textContent).not.toContain('2 of 3');
		expect(screen.getByTestId('review-root-policy').textContent).toContain('It stays unless you pick');
		expect(radio('officer').checked).toBe(false);
	});

	it("shows the founder's earlier pick as picked", () => {
		const earlier: SetupRootPolicy = {
			...undecided,
			policy: { m: 1, n: 1, threshold_of: 'cast' },
			decided: true,
			chosen_by: 'governance',
			shown: 'a majority of the votes cast'
		};
		render(RootPolicyRow, { root: earlier, choice: 'vote', thresholdPercent: 50, quorumPercent: 25 });
		expect(radio('vote').checked).toBe(true);
		expect(meaning()).toContain('at least 25 % of all members must vote');
	});
});


describe('the rule a root vote follows, whatever its policy names', () => {
	it("shows a codex's root quorum of 40 % as the realm-wide 10 % that applies", () => {
		const byCodex: SetupRootPolicy = {
			department: 'Administration',
			policy: { m: 1, n: 1, threshold_of: 'cast', quorum: 40_000_000 },
			decided: true,
			chosen_by: 'codex',
			shown: 'a majority of the votes cast, quorum 40 %'
		};
		render(RootPolicyRow, { root: byCodex, thresholdPercent: 50, quorumPercent: 10 });
		const row = screen.getByTestId('review-root-policy').textContent ?? '';
		expect(row).toContain('at least 10 % of all members must vote');
		expect(row).not.toContain('40 %');
	});

	it('shows the two thirds a realm votes by, not a majority', async () => {
		render(RootPolicyRow, { root: undecided, thresholdPercent: 66.7, quorumPercent: 20 });
		await fireEvent.click(radio('vote'));
		expect(meaning()).toContain('more than 66.7 % of the votes cast; at least 20 %');
	});
});
