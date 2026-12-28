import { describe, expect, it } from 'vitest';
import {
	DEFAULT_QUORUM_PERCENT,
	declaredVoting,
	founderLaunchError,
	founderRules,
	launchGovernance,
	ROOT_POLICIES,
	rootChoiceOf,
	rootNobodyActs,
	rootPolicyBlocksLaunch,
	rootPolicyIsVote,
	rootPolicyToSend,
	rootVoteThreshold,
	quorumFromPercent,
	votingWindowToSend,
	canAdvanceFromCodexStep,
	canAdvanceFromWelcomeStep,
	canNavigateToWizardStep,
	codexDefaultsApply,
	holdsOwnImages,
	getCodexStepPrimaryLabel,
	getNextWizardStep,
	getPreviousWizardStep,
	getWelcomeAdvanceStep,
	isCodexChosen,
	isCodexInstalled,
	isCodexPrimaryActionDisabled,
	isTokenContinueDisabled,
	applyDraftTokenDidPersist,
	firstFailedLaunchStepError,
	founderConfigureTokenFromSetupState,
	isFailedOrRunningLaunch,
	reconcileCodexVersion,
	resolveInitialWizardStep,
	resolveReviewTokenSymbol,
	resolveSelectedCodexVersion,
	shouldClearCodexAdvanceError,
	isSetupCatalogCodex,
	stepToUrlToken,
	urlTokenToStep
} from './wizardLogic';
import type { SetupState } from './types';
import { catalogTokenOptions, tokenDraftFromChoice } from './sharedTokens';

const installedState: SetupState = {
	status: 'setup',
	creator: 'abc',
	is_caller_authorized: true,
	codex: { package: 'agora', version: '0.9.5' },
	token: null,
	branding: null
};

const draftChosenState: SetupState = {
	status: 'setup',
	creator: 'abc',
	is_caller_authorized: true,
	codex: null,
	token: null,
	branding: null,
	draft: {
		step: 'codex',
		codex: { package: 'agora', version: '0.9.5' }
	}
};

const freshState: SetupState = {
	status: 'setup',
	creator: 'abc',
	is_caller_authorized: true,
	codex: null,
	token: null,
	branding: null
};

describe('wizardLogic', () => {
	it('detects installed codex from setup state', () => {
		expect(isCodexInstalled(installedState)).toBe(true);
		expect(isCodexInstalled({ ...installedState, codex: null })).toBe(false);
	});

	it('detects chosen codex from draft or installed backend state', () => {
		expect(isCodexChosen(draftChosenState)).toBe(true);
		expect(isCodexChosen(installedState)).toBe(true);
		expect(isCodexChosen(freshState)).toBe(false);
		expect(isCodexChosen(null)).toBe(false);
	});

	it('allows advancing when draft or backend has a codex', () => {
		expect(canAdvanceFromCodexStep(draftChosenState)).toBe(true);
		expect(canAdvanceFromCodexStep(installedState)).toBe(true);
		expect(canAdvanceFromCodexStep(freshState)).toBe(false);
	});

	it('falls back to draft then installed version when UI selection is empty', () => {
		expect(resolveSelectedCodexVersion('', draftChosenState)).toBe('0.9.5');
		expect(resolveSelectedCodexVersion('', installedState)).toBe('0.9.5');
		expect(resolveSelectedCodexVersion('0.9.4', installedState)).toBe('0.9.4');
	});

	it('keeps saved version when catalog list omits it', () => {
		const versions = ['0.9.6', '1.0.0'];
		expect(
			reconcileCodexVersion(versions, '', '0.9.5', (v) => v[v.length - 1] ?? '')
		).toBe('0.9.5');
	});

	it('uses latest catalog version when nothing is selected or saved', () => {
		const versions = ['0.9.4', '0.9.5'];
		expect(reconcileCodexVersion(versions, '', undefined, (v) => v[v.length - 1] ?? '')).toBe(
			'0.9.5'
		);
	});

	describe('codex primary action', () => {
		it('always labels continue when not busy', () => {
			expect(getCodexStepPrimaryLabel(freshState, false)).toBe('Continue');
			expect(getCodexStepPrimaryLabel(installedState, false)).toBe('Continue');
			expect(getCodexStepPrimaryLabel(freshState, true)).toBe('Continuing…');
		});

		it('requires codex and version selection on a fresh realm', () => {
			expect(isCodexPrimaryActionDisabled(false, 'agora', '0.9.5', freshState)).toBe(false);
			expect(isCodexPrimaryActionDisabled(false, '', '0.9.5', freshState)).toBe(true);
			expect(isCodexPrimaryActionDisabled(false, 'agora', '', freshState)).toBe(true);
		});

		it('enables continue when codex is already chosen', () => {
			expect(isCodexPrimaryActionDisabled(false, '', '', draftChosenState)).toBe(false);
		});
	});

	describe('welcome step', () => {
		it('always allows advancing to codex without backend state', () => {
			expect(canAdvanceFromWelcomeStep()).toBe(true);
			expect(getWelcomeAdvanceStep()).toBe('codex');
		});

		it('places welcome first in the step order', () => {
			expect(getPreviousWizardStep('welcome')).toBeNull();
			expect(getPreviousWizardStep('codex')).toBe('welcome');
			expect(getNextWizardStep('welcome')).toBe('codex');
			expect(getNextWizardStep('review')).toBeNull();
		});

		it('allows navigation from welcome to codex without a chosen codex', () => {
			expect(canNavigateToWizardStep('welcome', 'codex', freshState)).toEqual({ allowed: true });
		});

		it('blocks skipping ahead from welcome past codex', () => {
			expect(canNavigateToWizardStep('welcome', 'token', freshState)).toEqual({
				allowed: false,
				showError: false,
				errorMessage: 'Choose a codex before continuing to later steps'
			});
		});
	});

	describe('back navigation', () => {
		it('returns the previous step for steps after welcome', () => {
			expect(getPreviousWizardStep('welcome')).toBeNull();
			expect(getPreviousWizardStep('codex')).toBe('welcome');
			expect(getPreviousWizardStep('token')).toBe('codex');
			expect(getPreviousWizardStep('branding')).toBe('token');
			expect(getPreviousWizardStep('languages')).toBe('branding');
			expect(getPreviousWizardStep('review')).toBe('languages');
			expect(getNextWizardStep('branding')).toBe('languages');
			expect(getNextWizardStep('languages')).toBe('review');
		});
	});

	describe('step navigation and banner scoping', () => {
		it('blocks skipping ahead from codex without a choice and surfaces the banner', () => {
			expect(canNavigateToWizardStep('codex', 'token', freshState)).toEqual({
				allowed: false,
				showError: true,
				errorMessage: 'Choose a codex before continuing to later steps'
			});
		});

		it('allows back navigation without the banner', () => {
			expect(canNavigateToWizardStep('token', 'codex', freshState)).toEqual({ allowed: true });
			expect(canNavigateToWizardStep('review', 'languages', freshState)).toEqual({ allowed: true });
			expect(canNavigateToWizardStep('languages', 'branding', freshState)).toEqual({ allowed: true });
		});

		it('allows forward navigation once codex is chosen', () => {
			expect(canNavigateToWizardStep('codex', 'token', draftChosenState)).toEqual({ allowed: true });
		});

		it('clears the codex banner when returning to the codex step', () => {
			expect(
				shouldClearCodexAdvanceError(
					'codex',
					'Choose a codex before continuing to later steps'
				)
			).toBe(true);
			expect(
				shouldClearCodexAdvanceError('token', 'Choose a codex before continuing to later steps')
			).toBe(false);
		});
	});

	describe('initial step resolution', () => {
		const failedLaunchState: SetupState = {
			...freshState,
			launch: {
				status: 'failed',
				phase: 'configure_token',
				steps: [
					{ name: 'install_codex', status: 'completed', error: null },
					{
						name: 'configure_token',
						status: 'failed',
						error: 'No treasury currency — set the treasury ledger canister in Realm Settings so the token symbol can be resolved'
					}
				],
				updated_at: '1'
			}
		};
		const runningLaunchState: SetupState = {
			...freshState,
			launch: { status: 'running', phase: 'install_codex', steps: [], updated_at: null }
		};

		it('prefers a reachable URL step', () => {
			expect(resolveInitialWizardStep(draftChosenState, 'token')).toBe('token');
		});

		it('resumes a running or failed launch on review when no step is requested', () => {
			expect(resolveInitialWizardStep(runningLaunchState, null)).toBe('review');
			expect(resolveInitialWizardStep(failedLaunchState, null)).toBe('review');
			expect(isFailedOrRunningLaunch(failedLaunchState)).toBe(true);
		});

		it('surfaces the fossil configure_token error for the top banner', () => {
			expect(firstFailedLaunchStepError(failedLaunchState.launch)).toContain('Realm Settings');
			expect(firstFailedLaunchStepError(runningLaunchState.launch)).toBe('');
			expect(firstFailedLaunchStepError(null)).toBe('');
		});

		it('does not trap a failed launch on review when the URL asks for token', () => {
			expect(resolveInitialWizardStep(failedLaunchState, 'token')).toBe('token');
			expect(resolveInitialWizardStep(failedLaunchState, 'launch')).toBe('review');
		});

		it('does not trap a running launch on review when the URL asks for token', () => {
			expect(resolveInitialWizardStep(runningLaunchState, 'token')).toBe('token');
		});

		it('allows the Token stepper after a failed launch even without a draft codex', () => {
			expect(canNavigateToWizardStep('review', 'token', failedLaunchState)).toEqual({
				allowed: true
			});
			expect(canNavigateToWizardStep('welcome', 'token', failedLaunchState)).toEqual({
				allowed: true
			});
			expect(canNavigateToWizardStep('welcome', 'token', freshState)).toEqual({
				allowed: false,
				showError: false,
				errorMessage: 'Choose a codex before continuing to later steps'
			});
		});

		it('falls back to the saved draft step', () => {
			expect(
				resolveInitialWizardStep(
					{ ...draftChosenState, draft: { ...draftChosenState.draft!, step: 'branding' } },
					null
				)
			).toBe('branding');
			expect(
				resolveInitialWizardStep(
					{ ...draftChosenState, draft: { ...draftChosenState.draft!, step: 'languages' } },
					null
				)
			).toBe('languages');
		});
	});

	describe('review token symbol and persist contract', () => {
		it('shows the persisted draft symbol, not the REALMS UI default', () => {
			expect(
				resolveReviewTokenSymbol({
					...freshState,
					draft: {
						token: {
							symbol: 'ckEURC',
							token_canister_id: 'pe5t5-diaaa-aaaar-qahwa-cai'
						}
					}
				})
			).toBe('ckEURC');
		});

		it('can show ckEURC from a symbol-only draft (ledger filled at save/launch)', () => {
			expect(
				resolveReviewTokenSymbol({
					...freshState,
					draft: { token: { symbol: 'ckEURC' } }
				})
			).toBe('ckEURC');
		});

		it('can show ckEURC from a string, {id}, or {existing} draft', () => {
			expect(
				resolveReviewTokenSymbol({
					...freshState,
					draft: { token: 'ckEURC' }
				})
			).toBe('ckEURC');
			expect(
				resolveReviewTokenSymbol({
					...freshState,
					draft: { token: { id: 'ckEURC' } }
				})
			).toBe('ckEURC');
			expect(
				resolveReviewTokenSymbol({
					...freshState,
					draft: { token: { existing: 'ckEURC' } }
				})
			).toBe('ckEURC');
		});

		it('treats an explicit skipped token as empty so review can say Skipped', () => {
			expect(resolveReviewTokenSymbol({ ...freshState, draft: { token: null } })).toBe('');
			expect(resolveReviewTokenSymbol(freshState)).toBe('');
		});

		it('Retry persist check rejects leftover success:true without a realm ledger', () => {
			const fossilState: SetupState = {
				...freshState,
				token: null,
				realm_token_canister_id: null
			};
			expect(
				applyDraftTokenDidPersist(
					'pe5t5-diaaa-aaaar-qahwa-cai',
					{ success: true },
					fossilState
				)
			).toBe(false);
			expect(
				applyDraftTokenDidPersist(
					'pe5t5-diaaa-aaaar-qahwa-cai',
					{ success: true, token: { token_canister_id: 'pe5t5-diaaa-aaaar-qahwa-cai' } },
					{ ...fossilState, token: null, realm_token_canister_id: '' }
				)
			).toBe(false);
			expect(
				applyDraftTokenDidPersist(
					'pe5t5-diaaa-aaaar-qahwa-cai',
					{ success: true, token: { token_canister_id: 'pe5t5-diaaa-aaaar-qahwa-cai' } },
					{
						...fossilState,
						token: { token_canister_id: 'pe5t5-diaaa-aaaar-qahwa-cai' },
						realm_token_canister_id: 'pe5t5-diaaa-aaaar-qahwa-cai'
					}
				)
			).toBe(true);
		});

		const catalogState: SetupState = {
			...freshState,
			token_catalog: catalogTokenOptions([{ symbol: 'ckEURC', ledger: 'eeeee-ee', decimals: 6 }])
		};

		it('Launch / Token Continue founder payload writes the draft ledger', () => {
			expect(
				founderConfigureTokenFromSetupState({
					...catalogState,
					draft: { token: { symbol: 'ckEURC', token_canister_id: 'eeeee-ee', decimals: 6 } }
				})
			).toEqual({ symbol: 'ckEURC', token_canister_id: 'eeeee-ee', decimals: 6 });
			expect(
				founderConfigureTokenFromSetupState({ ...catalogState, draft: { token: null } })
			).toBeNull();
		});

		it('fills a symbol-only draft from the catalog the backend reports', () => {
			expect(
				founderConfigureTokenFromSetupState({ ...catalogState, draft: { token: { symbol: 'ckEURC' } } })
			).toEqual({ symbol: 'ckEURC', token_canister_id: 'eeeee-ee', decimals: 6 });
			// No catalog from the backend: nothing to fill from, fail closed.
			expect(
				founderConfigureTokenFromSetupState({ ...freshState, draft: { token: { symbol: 'ckEURC' } } })
			).toBeNull();
		});

		it('maps a catalog ckEURC choice to the ledger configure_token reads', () => {
			const options = catalogState.token_catalog ?? [];
			const token = tokenDraftFromChoice('ckEURC', { symbol: '', token_canister_id: '' }, options);
			expect(token).toEqual({ symbol: 'ckEURC', token_canister_id: 'eeeee-ee', decimals: 6 });
			expect(
				resolveReviewTokenSymbol({
					...freshState,
					draft: { token: { symbol: String(token!.symbol), token_canister_id: String(token!.token_canister_id) } }
				})
			).toBe('ckEURC');
		});
	});

	describe('url token mapping', () => {
		it('maps review to launch in the URL', () => {
			expect(stepToUrlToken('review')).toBe('launch');
			expect(stepToUrlToken('welcome')).toBe('welcome');
			expect(stepToUrlToken('codex')).toBe('codex');
			expect(stepToUrlToken('token')).toBe('token');
			expect(stepToUrlToken('branding')).toBe('branding');
			expect(stepToUrlToken('languages')).toBe('languages');
		});

		it('maps launch back to review and rejects unknown tokens', () => {
			expect(urlTokenToStep('launch')).toBe('review');
			expect(urlTokenToStep('welcome')).toBe('welcome');
			expect(urlTokenToStep('codex')).toBe('codex');
			expect(urlTokenToStep('token')).toBe('token');
			expect(urlTokenToStep('branding')).toBe('branding');
			expect(urlTokenToStep('languages')).toBe('languages');
			expect(urlTokenToStep('review')).toBeNull();
			expect(urlTokenToStep('')).toBeNull();
			expect(urlTokenToStep('unknown')).toBeNull();
		});
	});

	describe('setup catalog filter', () => {
		it('hides shared and unfinished packages', () => {
			expect(isSetupCatalogCodex('agora')).toBe(true);
			expect(isSetupCatalogCodex('syntropia')).toBe(true);
			expect(isSetupCatalogCodex('dominion')).toBe(true);
			expect(isSetupCatalogCodex('common')).toBe(false);
			expect(isSetupCatalogCodex('westminster')).toBe(false);
			expect(isSetupCatalogCodex('_common')).toBe(false);
		});
	});
});

describe('codex default branding', () => {
	const shown = { hasLogo: true, hasBackground: true };

	it("keeps the realm's images when a fresh browser picks another codex", () => {
		// A fresh browser shows the realm's images, bound to no codex ('') and marked customized by the page.
		const realmHoldsImages = holdsOwnImages(['data:logo', 'data:background'], new Set());
		expect(realmHoldsImages).toBe(true);
		for (const codexId of ['syntropia', 'agora']) {
			expect(codexDefaultsApply({ codexId, boundCodexId: '', customized: true, ...shown, realmHoldsImages })).toBe(false);
		}
	});

	it("swaps one codex's defaults for another's when the realm holds only defaults this page applied", () => {
		const applied = new Set(['data:logo-a', 'data:background-a']);
		const realmHoldsImages = holdsOwnImages(['data:logo-a', 'data:background-a'], applied);
		expect(realmHoldsImages).toBe(false);
		const picked = { codexId: 'agora', boundCodexId: 'syntropia', customized: true };
		expect(codexDefaultsApply({ ...picked, ...shown, realmHoldsImages })).toBe(true);
	});

	it('applies defaults to a realm without images, once per codex', () => {
		const realmHoldsImages = holdsOwnImages([undefined, ''], new Set());
		expect(realmHoldsImages).toBe(false);
		const fresh = { customized: false, realmHoldsImages };
		const none = { hasLogo: false, hasBackground: false };
		expect(codexDefaultsApply({ codexId: 'syntropia', boundCodexId: '', ...fresh, ...none })).toBe(true);
		expect(codexDefaultsApply({ codexId: 'syntropia', boundCodexId: 'syntropia', ...fresh, ...shown })).toBe(false);
		expect(codexDefaultsApply({ codexId: '', boundCodexId: '', ...fresh, ...none })).toBe(false);
	});
});

describe('the voting window of realm-wide votes', () => {
	it('is the one the codex declares, such as 14 days, and none for a manifest without one', () => {
		expect(declaredVoting({ governance: { voting_window_days: 14 } }).windowDays).toBe(14);
		expect(declaredVoting({ governance: { voting_window_days: 0 } }).windowDays).toBe(0);
		expect(declaredVoting({ governance: { quorum_percent: 20 } }).windowDays).toBeNull();
		expect(declaredVoting({ governance: { voting_window_days: -1 } }).windowDays).toBeNull();
	});

	it('is left to the codex unless the founder changes it', () => {
		const fortnight = { quorumPercent: 20, windowDays: 14 };
		expect(votingWindowToSend(14, fortnight, false)).toBeUndefined();
		expect(votingWindowToSend(3, fortnight, true)).toBe(3 * 86400);
		expect(votingWindowToSend(0, fortnight, true)).toBe(0);
	});

	it("is sent when the founder changed it back to the codex's, which an earlier launch attempt may have replaced", () => {
		expect(votingWindowToSend(14, { quorumPercent: 20, windowDays: 14 }, true)).toBe(14 * 86400);
	});

	it('is sent when the codex declares none, the 7 days filled in included', () => {
		const none = { quorumPercent: null, windowDays: null };
		expect(votingWindowToSend(7, none, false)).toBe(7 * 86400);
		expect(votingWindowToSend(2.5, none, true)).toBe(2.5 * 86400);
	});

	it('is sent only when the founder changed it, when the codex could not be read', () => {
		expect(votingWindowToSend(7, null, false)).toBeUndefined();
		expect(votingWindowToSend(7, undefined, false)).toBeUndefined();
		expect(votingWindowToSend(3, null, true)).toBe(3 * 86400);
	});
});

describe('the voting rules the launch sends', () => {
	const declaresBoth = { quorumPercent: 20, windowDays: 14 };
	const declaresNone = { quorumPercent: null, windowDays: null };

	it('sends no quorum and no window when the codex could not be read and the founder changed nothing', () => {
		const launch = { days: 7, quorumPercent: 20, declared: null, windowTouched: false };
		expect(launchGovernance(launch)).toEqual({ governance: {} });
		expect(launchGovernance({ ...launch, quorumPercent: 'many' })).toEqual({ governance: {} });
	});

	it('sends the window the founder changed, never a quorum, when the codex could not be read', () => {
		expect(launchGovernance({ days: 3, quorumPercent: 20, declared: null, windowTouched: true })).toEqual({
			governance: { voting_window: 3 * 86400, window_chosen: true }
		});
	});

	it('leaves both rules to the codex that declares them while the founder keeps its window', () => {
		expect(launchGovernance({ days: 14, quorumPercent: 20, declared: declaresBoth, windowTouched: false })).toEqual({
			governance: {}
		});
		expect(launchGovernance({ days: 14, quorumPercent: 20, declared: declaresBoth, windowTouched: true })).toEqual({
			governance: { voting_window: 14 * 86400, window_chosen: true }
		});
		expect(launchGovernance({ days: 2, quorumPercent: 20, declared: declaresBoth, windowTouched: true })).toEqual({
			governance: { voting_window: 2 * 86400, window_chosen: true }
		});
	});

	it("sends the founder's quorum, 0 included, and the window when the codex declares neither", () => {
		expect(launchGovernance({ days: 7, quorumPercent: 0, declared: declaresNone, windowTouched: false })).toEqual({
			governance: { voting_window: 7 * 86400, window_chosen: false, voting_quorum: 0 }
		});
		expect(launchGovernance({ days: 7, quorumPercent: 150, declared: declaresNone, windowTouched: false })).toEqual({
			error: 'The quorum is a share of the members, a percentage from 0 to 100'
		});
	});

	it('refuses a window that is no number of days', () => {
		for (const days of [-1, 'soon', null, '', undefined]) {
			expect(launchGovernance({ days, quorumPercent: 20, declared: declaresBoth, windowTouched: true })).toEqual({
				error: 'The voting window is a number of days, 0 or more'
			});
		}
	});
});

describe('the voting rules the founder already set in the realm', () => {
	it('are those governance chose, as the review shows them', () => {
		expect(
			founderRules({
				voting_quorum: { value: 30_000_000, chosen_by: 'governance' },
				voting_window: { value: 10 * 86400, chosen_by: 'governance' },
				voting_threshold: { value: 50_000_000, chosen_by: 'codex' }
			})
		).toEqual({ quorumPercent: 30, windowDays: 10, thresholdPercent: null });
		expect(founderRules({ voting_quorum: { value: 0, chosen_by: 'governance' } }).quorumPercent).toBe(0);
	});

	it('are none where a codex or nobody chose them, or the realm does not say', () => {
		const rules = {
			voting_quorum: { value: 20_000_000, chosen_by: 'codex' as const },
			voting_window: { value: 7 * 86400, chosen_by: '' as const }
		};
		const none = { quorumPercent: null, windowDays: null, thresholdPercent: null };
		expect(founderRules(rules)).toEqual(none);
		expect(founderRules({ voting_quorum: { value: null, chosen_by: '' } })).toEqual(none);
		expect(founderRules(undefined)).toEqual(none);
	});

	it("keep sending the founder's quorum after a failed launch, over the one the next codex declares", () => {
		// The first codex declared none, the founder's 30 % reached the realm, the launch failed, and the founder chose
		// a codex that declares 20 %: the realm keeps 30 %, so the review shows it and the launch sends what it shows.
		const declares20 = { quorumPercent: 20, windowDays: 7 };
		const launch = { days: 7, quorumPercent: 30, declared: declares20, windowTouched: false, quorumChosen: true };
		expect(launchGovernance(launch)).toEqual({ governance: { voting_quorum: 30_000_000 } });
		expect(launchGovernance({ ...launch, quorumPercent: 20 })).toEqual({ governance: { voting_quorum: 20_000_000 } });
		expect(launchGovernance({ ...launch, declared: null })).toEqual({ governance: { voting_quorum: 30_000_000 } });
	});

	it('keep sending the window the founder set after a failed launch, back to the codex value included', () => {
		// The founder set 10 days, the launch failed, and they went back to the codex's 14: 14 is sent, not left out.
		const launch = { days: 14, quorumPercent: 20, declared: { quorumPercent: 20, windowDays: 14 }, windowTouched: true };
		expect(launchGovernance(launch)).toEqual({ governance: { voting_window: 14 * 86400, window_chosen: true } });
	});
});

describe('the quorum of realm-wide votes', () => {
	it('is the one the codex declares, 0 included, and none for a manifest without one', () => {
		const quorum = (manifest: Record<string, unknown>) => declaredVoting(manifest).quorumPercent;
		expect(quorum({ governance: { quorum_percent: 20 } })).toBe(20);
		expect(quorum({ governance: { quorum_percent: 0 } })).toBe(0);
		expect(quorum({ governance: { voting_window_days: 7 } })).toBeNull();
		expect(quorum({})).toBeNull();
		expect(quorum({ governance: null })).toBeNull();
		expect(quorum({ governance: { quorum_percent: 'twenty' } })).toBeNull();
		expect(quorum({ governance: { quorum_percent: 150 } })).toBeNull();
		expect(quorum({ governance: { quorum_percent: true } })).toBeNull();
	});

	it('takes the founder\'s percentage from 0 to 100, as hundred-millionths', () => {
		expect(DEFAULT_QUORUM_PERCENT).toBe(20);
		expect(quorumFromPercent(20)).toEqual({ quorum: 20_000_000 });
		expect(quorumFromPercent(0)).toEqual({ quorum: 0 });
		expect(quorumFromPercent('12.5')).toEqual({ quorum: 12_500_000 });
		for (const wrong of [null, '', -1, 101, 'many', undefined]) {
			expect(quorumFromPercent(wrong)).toHaveProperty('error');
		}
	});

	it('turns the realm\'s refusal of a launch with no quorum into a step the founder can take', () => {
		expect(founderLaunchError('nobody has decided the quorum of realm-wide votes: ...')).toMatch(
			/no quorum for its votes yet\. Enter one under "Quorum"/
		);
		expect(founderLaunchError('name the realm first')).toBe('name the realm first');
		expect(founderLaunchError(null)).toBe('');
	});
});


describe('who decides for the realm after the launch (the root department)', () => {
	const undecided = { department: 'Administration', policy: { m: 1, n: 1 }, decided: false, chosen_by: '' as const };

	it('offers two choices and picks none: the launch waits for the founder', () => {
		expect(ROOT_POLICIES).toEqual({ officer: { m: 1, n: 1 }, vote: { m: 1, n: 1, threshold_of: 'cast' } });
		expect(rootPolicyBlocksLaunch(undecided, null)).toBe(true);
		expect(rootPolicyBlocksLaunch(undecided, 'vote')).toBe(false);
		expect(rootPolicyToSend(undecided, null)).toBeNull();
		expect(rootPolicyToSend(undecided, 'vote')).toEqual({ m: 1, n: 1, threshold_of: 'cast' });
		expect(rootPolicyToSend(undecided, 'officer')).toEqual({ m: 1, n: 1 });
	});

	it('waits, under one officer nobody could be, until the founder asks for an empty root', () => {
		const nobody = { ...undecided, decided: true, chosen_by: 'governance' as const, officer: '' };
		expect(rootNobodyActs(nobody, null)).toBe(true);
		expect(rootPolicyBlocksLaunch(nobody, null)).toBe(true);
		expect(rootPolicyBlocksLaunch(nobody, null, true)).toBe(false);
		expect(rootNobodyActs(nobody, 'vote')).toBe(false); // a vote needs no officer
		const nobodyYet = { ...undecided, officer: '' };
		expect(rootPolicyBlocksLaunch(nobodyYet, 'officer')).toBe(true);
		expect(rootPolicyBlocksLaunch(nobodyYet, 'officer', true)).toBe(false);
		expect(rootNobodyActs(undecided, 'officer')).toBe(false); // a realm that does not report the officer: unknown
		expect(rootNobodyActs({ ...nobody, officer: 'founder-principal' }, 'officer')).toBe(false); // on GaaS, the founder
		const byCodex = {
			...undecided,
			policy: { m: 2, n: 2, threshold_of: 'cast' as const },
			decided: true,
			chosen_by: 'codex' as const,
			officer: ''
		};
		expect(rootNobodyActs(byCodex, 'officer')).toBe(false); // a codex's vote stands, whatever was picked
		expect(rootNobodyActs(nobodyYet, null)).toBe(false); // the choice itself waits first
	});

	it('reads a vote as the realm does: cast, more than 1 of 1, a quorum or a veto make one', () => {
		expect(rootPolicyIsVote({ m: 1, n: 1 })).toBe(false);
		expect(rootPolicyIsVote({ m: 1, n: 1, threshold_of: 'cast' })).toBe(true);
		expect(rootPolicyIsVote({ m: 2, n: 3 })).toBe(true);
		expect(rootPolicyIsVote({ m: 1, n: 1, quorum: 5 })).toBe(true);
		expect(rootPolicyIsVote({ m: 1, n: 1, veto: ['x'] })).toBe(true);
	});

	it('never sends over a codex decision, and leaves a policy set otherwise alone unless the founder picks', () => {
		const byCodex = { ...undecided, decided: true, chosen_by: 'codex' as const };
		expect(rootPolicyToSend(byCodex, 'officer')).toBeNull();
		expect(rootPolicyBlocksLaunch(byCodex, null)).toBe(false);
		const twoOfThree = { ...undecided, policy: { m: 2, n: 3 }, decided: true, chosen_by: 'governance' as const };
		expect(rootChoiceOf(twoOfThree.policy)).toBeNull();
		expect(rootPolicyBlocksLaunch(twoOfThree, null)).toBe(false);
		expect(rootPolicyToSend(twoOfThree, null)).toBeNull();
		expect(rootPolicyToSend(twoOfThree, 'vote')).toEqual({ m: 1, n: 1, threshold_of: 'cast' });
	});

	it("sends nothing when the founder's earlier pick stands", () => {
		const earlier = { ...undecided, policy: { m: 1, n: 1, threshold_of: 'cast' as const }, decided: true,
			chosen_by: 'governance' as const };
		expect(rootChoiceOf(earlier.policy)).toBe('vote');
		expect(rootPolicyToSend(earlier, 'vote')).toBeNull();
		expect(rootPolicyToSend(earlier, 'officer')).toEqual({ m: 1, n: 1 });
	});
});


describe('the rule that decides a root vote', () => {
	const root = (threshold: number) => ({
		department: 'Administration',
		policy: { m: 2, n: 3 },
		decided: true,
		chosen_by: 'governance' as const,
		realm_rule: { threshold, words: '' }
	});
	const nobody = { quorumPercent: null, windowDays: null, thresholdPercent: null };

	it("is the realm's own: the founder's threshold, else the codex's, else the realm's as it stands", () => {
		expect(rootVoteThreshold(root(66_666_667), { ...nobody, thresholdPercent: 66.7 }, null)).toBe(66.7);
		expect(rootVoteThreshold(root(50_000_000), nobody, { ...nobody, thresholdPercent: 60 })).toBe(60);
		expect(rootVoteThreshold(root(66_666_667), nobody, nobody)).toBe(66.7);
		expect(rootVoteThreshold(root(50_000_000), nobody, null)).toBeNull(); // the codex's, not read yet
	});

	it('reads the threshold a codex declares as a share of the votes cast', () => {
		expect(declaredVoting({ governance: { approval_threshold: 0.5 } }).thresholdPercent).toBe(50);
		expect(declaredVoting({ governance: { approval_threshold: 2 / 3 } }).thresholdPercent).toBe(66.7);
		expect(declaredVoting({ governance: { approval_threshold: 1 } }).thresholdPercent).toBeNull();
	});
});

describe('isTokenContinueDisabled', () => {
	const [btc, eurc, test] = catalogTokenOptions([
		{ symbol: 'ckBTC', ledger: 'b', available: false },
		{ symbol: 'ckEURC', ledger: 'e' },
		{ symbol: 'TEST', ledger: 't', monetary: false }
	]);
	const disabled = (choice: string, { busy = false, noMoney = false, custom = ['', '', ''] } = {}) =>
		isTokenContinueDisabled(busy, choice, [btc, eurc, test], noMoney, custom);

	it('refuses a saved token the realm no longer offers', () => {
		expect([disabled('ckBTC'), disabled('ckEURC'), disabled('TEST')]).toEqual([true, false, false]);
		expect([disabled('ckEURC', { noMoney: true }), disabled('TEST', { noMoney: true })]).toEqual([true, false]);
	});

	it('waits for a choice, and for every field of a custom token', () => {
		expect([disabled(''), disabled('TEST', { busy: true }), disabled('custom')]).toEqual([true, true, true]);
		expect(disabled('custom', { custom: ['MINE', 'm', ' '] })).toBe(true);
		expect(disabled('custom', { custom: ['MINE', 'm', 'i'] })).toBe(false);
	});
});
