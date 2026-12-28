import type { SetupGovernance, SetupRootPolicy, SetupRootPolicyValue, SetupState, SetupVotingRule } from './types';
import { isTokenChoiceSelectable } from '$lib/config/hostTestFlags';
import { CUSTOM_TOKEN_ID, configureTokenPayload, type CatalogTokenDraftInput, type SharedTokenOption } from './sharedTokens';

export type WizardStep = 'welcome' | 'codex' | 'token' | 'branding' | 'languages' | 'review';

export type WizardStepUrlToken = 'welcome' | 'codex' | 'token' | 'branding' | 'languages' | 'launch';

export const WIZARD_STEPS: WizardStep[] = [
	'welcome',
	'codex',
	'token',
	'branding',
	'languages',
	'review'
];

export const WIZARD_STEP_URL_TOKENS: WizardStepUrlToken[] = [
	'welcome',
	'codex',
	'token',
	'branding',
	'languages',
	'launch'
];

/** Shared / unfinished packages that must not appear in the setup catalog. */
export const HIDDEN_SETUP_CODICES = new Set(['common', 'westminster', '_common']);

export function isSetupCatalogCodex(id: string): boolean {
	return Boolean(id.trim()) && !HIDDEN_SETUP_CODICES.has(id.trim());
}

export const LAUNCH_PHASES = [
	{ name: 'install_extensions', label: 'Install extensions' },
	{ name: 'install_codex', label: 'Install codex' },
	{ name: 'configure_token', label: 'Configure token' },
	{ name: 'upload_branding', label: 'Upload branding' },
	{ name: 'apply_identity', label: 'Apply identity' },
	{ name: 'configure_governance', label: 'Configure governance' },
	{ name: 'complete', label: 'Complete setup' }
] as const;

/** The realm-wide quorum the wizard fills in when the codex declares none: 20 %, what the shipped codices declare. */
export const DEFAULT_QUORUM_PERCENT = 20;

/** The voting rules a codex declares, as the review shows them; null for each it does not declare. */
export interface DeclaredVoting {
	quorumPercent: number | null;
	windowDays: number | null;
	/** The share of the votes cast the yes votes must exceed, as a percentage (``approval_threshold`` 0.5 → 50). */
	thresholdPercent?: number | null;
}

/**
 * What a codex manifest declares under ``governance``, which the realm applies when the codex is installed: the
 * realm-wide quorum (``quorum_percent``, a percentage, 0 included) and the voting window (``voting_window_days``). Null
 * for one it does not declare, or a value the realm would refuse.
 */
export function declaredVoting(manifest: Record<string, unknown>): DeclaredVoting {
	const governance = manifest.governance;
	const declared = governance && typeof governance === 'object' ? (governance as Record<string, unknown>) : {};
	const quorum = declared.quorum_percent;
	const window = declared.voting_window_days;
	const threshold = declared.approval_threshold;
	return {
		quorumPercent: typeof quorum === 'number' && Number.isFinite(quorum) && quorum >= 0 && quorum <= 100 ? quorum : null,
		windowDays: typeof window === 'number' && Number.isFinite(window) && window >= 0 ? window : null,
		thresholdPercent:
			typeof threshold === 'number' && Number.isFinite(threshold) && threshold > 0 && threshold < 1
				? Math.round(threshold * 1000) / 10
				: null
	};
}

/**
 * The voting rules the founder already set in the realm (``chosen_by`` governance), as the review shows them: an
 * earlier launch attempt that failed after its governance_update leaves them, and they stand over what the codex
 * declares. Null for each rule the founder has not set.
 */
export function founderRules(rules: Record<string, SetupVotingRule> | null | undefined): DeclaredVoting {
	const chosen = (name: string) => {
		const rule = rules?.[name];
		return rule && rule.chosen_by === 'governance' && typeof rule.value === 'number' ? rule.value : null;
	};
	const quorum = chosen('voting_quorum');
	const window = chosen('voting_window');
	const threshold = chosen('voting_threshold');
	return {
		quorumPercent: quorum === null ? null : quorum / 1_000_000,
		windowDays: window === null ? null : window / 86400,
		thresholdPercent: threshold === null ? null : Math.round(threshold / 100_000) / 10
	};
}

/**
 * The voting window, in seconds, that the launch sends, or undefined to leave the codex's: the founder's ``days``
 * whenever they ``touched`` the field, even back to the value the codex declares (an earlier attempt may have sent
 * another), and whenever the codex was read and declares none.
 */
export function votingWindowToSend(
	days: number,
	declared: DeclaredVoting | null | undefined,
	touched: boolean
): number | undefined {
	const declaresNone = declared !== undefined && declared !== null && declared.windowDays === null;
	return touched || declaresNone ? Math.round(days * 86400) : undefined;
}

/** The founder's quorum, a percentage from 0 to 100, as governance_update takes it (hundred-millionths), or why not. */
export function quorumFromPercent(value: unknown): { quorum: number } | { error: string } {
	const percent = typeof value === 'number' ? value : typeof value === 'string' && value.trim() ? Number(value) : NaN;
	if (!Number.isFinite(percent) || percent < 0 || percent > 100) {
		return { error: 'The quorum is a share of the members, a percentage from 0 to 100' };
	}
	return { quorum: Math.round(percent * 1_000_000) };
}

/**
 * The voting rules the launch keeps in the draft and sends with governance_update: the window from
 * ``votingWindowToSend`` (with whether the founder changed it, kept in the draft only), and the founder's quorum when
 * the founder already set one in the realm (``quorumChosen``, which stands over the codex's) or the codex was read and
 * declares none. Otherwise no quorum: the realm applies what the codex declares, also when it could not be read
 * (``declared`` null). Or why the founder's values cannot be sent.
 */
export function launchGovernance(choice: {
	days: unknown;
	quorumPercent: unknown;
	declared: DeclaredVoting | null;
	windowTouched: boolean;
	quorumChosen?: boolean;
}): { governance: SetupGovernance } | { error: string } {
	const days = Number(choice.days);
	if (choice.days === null || choice.days === '' || !Number.isFinite(days) || days < 0) {
		return { error: 'The voting window is a number of days, 0 or more' };
	}
	const declaresNone = choice.declared !== null && choice.declared.quorumPercent === null;
	const asked = choice.quorumChosen === true || declaresNone;
	const quorum = asked ? quorumFromPercent(choice.quorumPercent) : null;
	if (quorum && 'error' in quorum) return quorum;
	const window = votingWindowToSend(days, choice.declared, choice.windowTouched);
	return {
		governance: {
			...(window === undefined ? {} : { voting_window: window, window_chosen: choice.windowTouched }),
			...(quorum ? { voting_quorum: quorum.quorum } : {})
		}
	};
}

/** What a failed launch step tells the founder: the realm's refusal, in words the founder can act on. */
export function founderLaunchError(error: string | null | undefined): string {
	const text = String(error || '');
	if (/nobody has decided the quorum/i.test(text)) {
		return (
			'The realm has no quorum for its votes yet. Enter one under "Quorum" in the review (20 % is common; 0 means ' +
			'a proposal passes on any number of votes) and launch again.'
		);
	}
	return text;
}

export function firstFailedLaunchStepError(
	launch?: {
		status?: string;
		steps?: Array<{ status?: string; error?: string | null }>;
	} | null
): string {
	if (!launch || launch.status !== 'failed' || !Array.isArray(launch.steps)) {
		return '';
	}
	const failed = launch.steps.find((step) => step.status === 'failed' && step.error);
	return String(failed?.error || '');
}

export function stepToUrlToken(step: WizardStep): WizardStepUrlToken {
	if (step === 'review') return 'launch';
	return step;
}

export function urlTokenToStep(token: string): WizardStep | null {
	const trimmed = token.trim();
	if (!trimmed || !(WIZARD_STEP_URL_TOKENS as string[]).includes(trimmed)) {
		return null;
	}
	if (trimmed === 'launch') return 'review';
	return trimmed as WizardStep;
}

const CODEX_ADVANCE_ERROR = 'Choose a codex before continuing to later steps';

/** True when backend setup state already has a codex installed. */
export function isCodexInstalled(state: SetupState | null | undefined): boolean {
	return Boolean(state?.codex?.package && state?.codex?.version);
}

/** True when the draft (or legacy installed codex) has a codex chosen. */
export function isCodexChosen(state: SetupState | null | undefined): boolean {
	const draftCodex = state?.draft?.codex;
	if (draftCodex?.package?.trim() && draftCodex?.version?.trim()) {
		return true;
	}
	return isCodexInstalled(state);
}

/**
 * Resolve the version to send for draft save / continue checks.
 * Prefer explicit UI selection, then draft, then installed backend version.
 */
export function resolveSelectedCodexVersion(
	selectedVersion: string,
	setupState: SetupState | null | undefined
): string {
	const trimmed = selectedVersion.trim();
	if (trimmed) return trimmed;
	const draftVersion = setupState?.draft?.codex?.version?.trim();
	if (draftVersion) return draftVersion;
	return setupState?.codex?.version?.trim() ?? '';
}

/**
 * Whether the codex step can advance without saving again.
 * Uses draft choice first, then legacy installed codex.
 */
export function canAdvanceFromCodexStep(setupState: SetupState | null | undefined): boolean {
	return isCodexChosen(setupState);
}

/**
 * Pick a default version for the codex picker without clobbering a saved version.
 */
export function reconcileCodexVersion(
	codexVersions: string[],
	selectedVersion: string,
	savedVersion: string | undefined,
	latestVersion: (versions: string[]) => string
): string {
	const saved = savedVersion?.trim() ?? '';
	if (saved) {
		return saved;
	}
	if (selectedVersion && codexVersions.includes(selectedVersion)) {
		return selectedVersion;
	}
	return latestVersion(codexVersions);
}

export function getPreviousWizardStep(current: WizardStep): WizardStep | null {
	const index = WIZARD_STEPS.indexOf(current);
	if (index <= 0) return null;
	return WIZARD_STEPS[index - 1] ?? null;
}

export function getNextWizardStep(current: WizardStep): WizardStep | null {
	const index = WIZARD_STEPS.indexOf(current);
	if (index < 0 || index >= WIZARD_STEPS.length - 1) return null;
	return WIZARD_STEPS[index + 1] ?? null;
}

/** Welcome always advances to codex without a backend call. */
export function getWelcomeAdvanceStep(): WizardStep {
	return 'codex';
}

export function canAdvanceFromWelcomeStep(): boolean {
	return true;
}

export function getCodexStepPrimaryLabel(_setupState: SetupState | null | undefined, busy: boolean): string {
	if (busy) return 'Continuing…';
	return 'Continue';
}

export function isCodexPrimaryActionDisabled(
	busy: boolean,
	selectedCodexId: string,
	selectedVersion: string,
	setupState: SetupState | null | undefined
): boolean {
	if (busy) return true;
	if (canAdvanceFromCodexStep(setupState)) return false;
	return !selectedCodexId.trim() || !selectedVersion.trim();
}

/** The token step continues with a token the founder may still choose, or a custom one that is filled in. */
export function isTokenContinueDisabled(
	busy: boolean,
	choice: string,
	options: SharedTokenOption[],
	monetaryDisabled: boolean,
	custom: string[]
): boolean {
	if (busy || !choice) return true;
	if (choice === CUSTOM_TOKEN_ID) return custom.some((value) => !value.trim());
	return !isTokenChoiceSelectable(options.find((token) => token.id === choice), monetaryDisabled);
}

export interface WizardStepNavigationResult {
	allowed: boolean;
	showError?: boolean;
	errorMessage?: string;
}

/** True when launch has started and the founder may still edit earlier steps. */
export function isFailedOrRunningLaunch(setupState: SetupState | null | undefined): boolean {
	const status = setupState?.launch?.status;
	return status === 'running' || status === 'failed';
}

/**
 * Stepper / programmatic navigation rules. Back navigation never mutates backend state.
 * The codex banner only appears when attempting to skip ahead from step 1.
 */
export function canNavigateToWizardStep(
	from: WizardStep,
	to: WizardStep,
	setupState: SetupState | null | undefined
): WizardStepNavigationResult {
	if (from === to) {
		return { allowed: true };
	}

	const fromIndex = WIZARD_STEPS.indexOf(from);
	const toIndex = WIZARD_STEPS.indexOf(to);
	if (fromIndex < 0 || toIndex < 0) {
		return { allowed: false };
	}

	if (toIndex <= fromIndex) {
		return { allowed: true };
	}

	if (from === 'welcome' && to === 'codex') {
		return { allowed: true };
	}

	// A failed/running launch must not trap the founder on review. Codex was
	// already required to start launch, so they may return to Token (or any
	// earlier step) to persist a ledger and retry.
	if (isFailedOrRunningLaunch(setupState)) {
		return { allowed: true };
	}

	if (!canAdvanceFromCodexStep(setupState)) {
		return {
			allowed: false,
			showError: from === 'codex',
			errorMessage: CODEX_ADVANCE_ERROR
		};
	}

	return { allowed: true };
}

export function shouldClearCodexAdvanceError(currentStep: WizardStep, error: string): boolean {
	return currentStep === 'codex' && error === CODEX_ADVANCE_ERROR;
}

export function resolveInitialWizardStep(
	setupState: SetupState,
	urlStepToken: string | null,
	canNavigate: typeof canNavigateToWizardStep = canNavigateToWizardStep
): WizardStep {
	if (urlStepToken) {
		const step = urlTokenToStep(urlStepToken);
		if (step) {
			if (canNavigate('welcome', step, setupState).allowed) {
				return step;
			}
			// After a failed/running launch the founder may deep-link back to
			// Token (or any earlier step) even if the first-run welcome gate
			// would still block skip-ahead.
			if (isFailedOrRunningLaunch(setupState)) {
				return step;
			}
		}
	}

	if (isFailedOrRunningLaunch(setupState)) {
		return 'review';
	}

	const draftStep = setupState.draft?.step;
	if (draftStep && draftStep !== 'welcome') {
		if (canNavigate('welcome', draftStep, setupState).allowed) {
			return draftStep;
		}
	}

	return 'welcome';
}

function tokenSymbolFromStoredValue(token: unknown): string {
	if (token == null) return '';
	if (typeof token === 'string') return token.trim();
	if (typeof token !== 'object') return '';
	const rec = token as { symbol?: unknown; id?: unknown; existing?: unknown };
	for (const key of ['symbol', 'id', 'existing'] as const) {
		const value = rec[key];
		if (typeof value === 'string' && value.trim()) return value.trim();
	}
	return '';
}

/**
 * Token label for Launch review. Uses persisted draft / applied token only,
 * so a skipped token stays skipped.
 * Accepts {symbol}, {id}, {existing}, or a bare symbol string.
 */
export function resolveReviewTokenSymbol(setupState: SetupState | null | undefined): string {
	const draftToken = setupState?.draft?.token;
	if (draftToken === null) {
		return '';
	}
	const fromDraft = tokenSymbolFromStoredValue(draftToken);
	if (fromDraft) return fromDraft;
	return tokenSymbolFromStoredValue(setupState?.token);
}

/**
 * Founder-auth ``setup_configure_token`` payload from persisted draft / applied
 * token. Token Continue and Launch start must call this so realm.token_canister_id
 * is written now — do not wait for the canister-identity launch tick.
 * An explicit skipped token (null) stays fail-closed.
 */
export function founderConfigureTokenFromSetupState(
	setupState: SetupState | null | undefined
): Record<string, string | number> | null {
	if (setupState?.draft?.token === null) return null;
	const token = (setupState?.draft?.token ?? setupState?.token ?? null) as CatalogTokenDraftInput;
	return configureTokenPayload(token, setupState?.token_catalog ?? []);
}

export function persistedRealmLedger(setupState: SetupState | null | undefined): string {
	const fromRealm = String(setupState?.realm_token_canister_id || '').trim();
	if (fromRealm) return fromRealm;
	const applied = setupState?.token;
	if (applied && typeof applied === 'object') {
		return String(
			(applied as { token_canister_id?: unknown }).token_canister_id || ''
		).trim();
	}
	return '';
}

/** True only when apply both claimed success and the ledger is on realm/setup.token. */
export function applyDraftTokenDidPersist(
	expectedLedger: string,
	applyResult: { success?: boolean; token?: { token_canister_id?: string } | null } | null,
	setupState?: SetupState | null
): boolean {
	const expected = (expectedLedger || '').trim();
	if (!expected) return false;
	if (!applyResult?.success) return false;
	const fromApply = String(applyResult.token?.token_canister_id || '').trim();
	if (fromApply !== expected) return false;
	return persistedRealmLedger(setupState) === expected;
}

/** Whether picking ``codexId`` puts its default logo and background in place of the images the wizard shows. */
export function codexDefaultsApply(o: {
	codexId: string;
	/** The codex the shown images belong to ('' when none: a fresh browser showing the realm's). */
	boundCodexId: string;
	/** The founder chose the shown images (uploaded, generated or saved). */
	customized: boolean;
	hasLogo: boolean;
	hasBackground: boolean;
	/** The realm holds an image the founder chose (holdsOwnImages): it stays whatever codex is picked. */
	realmHoldsImages: boolean;
}): boolean {
	if (!o.codexId || o.realmHoldsImages) return false;
	if (o.customized && o.boundCodexId === o.codexId) return false;
	return !(o.hasLogo && o.hasBackground && o.boundCodexId === o.codexId);
}

/** Whether one of the realm's ``images`` is not a codex default this page applied: then the founder chose it. */
export function holdsOwnImages(images: unknown[], appliedDefaults: ReadonlySet<string>): boolean {
	return images.some((image) => typeof image === 'string' && image !== '' && !appliedDefaults.has(image));
}


/** Who decides for the realm after the launch, as the founder picks it: one officer, or a vote of all members. */
export type RootChoice = 'officer' | 'vote';

/** The root policy each choice sets: 1 of 1, or 1 of 1 counted over the votes cast, which is always a vote. */
export const ROOT_POLICIES: Record<RootChoice, SetupRootPolicyValue> = {
	officer: { m: 1, n: 1 },
	vote: { m: 1, n: 1, threshold_of: 'cast' }
};

/** Whether ``policy`` puts the root's calls to a vote: the realm's direct() read the other way round. */
export function rootPolicyIsVote(policy: Partial<SetupRootPolicyValue> | null | undefined): boolean {
	const p = policy ?? {};
	const direct =
		Number(p.m ?? 1) <= 1 &&
		Number(p.n ?? 1) <= 1 &&
		!p.quorum &&
		!(Array.isArray(p.veto) && p.veto.length) &&
		p.threshold_of !== 'cast';
	return !direct;
}

/** Which of the two choices ``policy`` is, or null for another (one set through the API, such as 2 of 3). */
export function rootChoiceOf(policy: Partial<SetupRootPolicyValue> | null | undefined): RootChoice | null {
	const p = policy ?? {};
	const plain =
		Number(p.m ?? 1) === 1 && Number(p.n ?? 1) === 1 && !p.quorum && !(Array.isArray(p.veto) && p.veto.length);
	if (!plain) return null;
	return p.threshold_of === 'cast' ? 'vote' : 'officer';
}

/**
 * The root policy the launch sends (department_set_policy), or null: never over a codex's decision; the founder's
 * pick where it is not the policy the realm already has; nothing where they picked nothing (a policy set before, even
 * one that is neither choice, is left alone).
 */
export function rootPolicyToSend(
	root: SetupRootPolicy | null | undefined,
	choice: RootChoice | null
): SetupRootPolicyValue | null {
	if (!root || root.chosen_by === 'codex' || choice === null) return null;
	if (root.decided && rootChoiceOf(root.policy) === choice) return null;
	return ROOT_POLICIES[choice];
}

/**
 * Whether the root would decide by one officer after the launch, by the founder's pick (never over a codex's decision)
 * or by the policy it has, and nobody could act as that officer: the realm then launches only with an empty root.
 */
export function rootNobodyActs(root: SetupRootPolicy | null | undefined, choice: RootChoice | null): boolean {
	if (!root || root.officer === undefined) return false; // a realm that does not say who the officer would be
	const policy = choice !== null && root.chosen_by !== 'codex' ? ROOT_POLICIES[choice] : root.policy;
	if (!root.decided && (choice === null || root.chosen_by === 'codex')) return false; // the choice still waits
	return !rootPolicyIsVote(policy) && !root.officer;
}

/**
 * Whether the launch waits on the root policy: nobody has decided it and the founder has not picked, or it decides by
 * one officer nobody could be and the founder has not asked for an empty root.
 */
export function rootPolicyBlocksLaunch(
	root: SetupRootPolicy | null | undefined,
	choice: RootChoice | null,
	emptyRoot = false
): boolean {
	if (!root) return false;
	if (!root.decided && choice === null) return true;
	return rootNobodyActs(root, choice) && !emptyRoot;
}

/**
 * The share of the votes cast a root vote must exceed, as a percentage: the realm's own rule decides the root's votes
 * (proposals.default_rule), whatever the policy names. The founder's threshold where they set one; else the one the
 * codex declares, which its install brings; else the realm's as it stands (``realm_rule``). Null while the codex's
 * cannot be known (its manifest unread).
 */
export function rootVoteThreshold(
	root: SetupRootPolicy | null | undefined,
	founder: DeclaredVoting,
	codex: DeclaredVoting | null | undefined
): number | null {
	const realm = root?.realm_rule ? Math.round(root.realm_rule.threshold / 100_000) / 10 : 50;
	if (founder.thresholdPercent != null) return founder.thresholdPercent;
	if (codex === null) return null;
	return codex?.thresholdPercent ?? realm;
}
