import type { SharedTokenOption } from './sharedTokens';

export type SetupLifecycleStatus = 'setup' | 'alpha' | string;

export type SetupDraftStep = 'welcome' | 'codex' | 'token' | 'branding' | 'languages' | 'review';

export interface SetupCodexSelection {
	package: string;
	version: string;
	params?: Record<string, unknown>;
}

export interface SetupIdentity {
	manifesto?: string;
	/** The realm's own terms, which people accept when they join; '' for none. */
	terms?: string;
	welcome_message?: string;
	languages?: string[];
	primary_language?: string;
}

export interface SetupGovernance {
	/** Seconds new realm-wide proposals stay open; 0 keeps them open until their outcome is certain. */
	voting_window?: number;
	/** The realm-wide quorum the founder chose, in hundred-millionths, when the codex declares none; 0 is a choice. */
	voting_quorum?: number;
	/** Whether the founder changed the window, so that it is theirs and not the one the codex declares; kept in the
	 * draft only, never sent. A draft saved before this was kept counts a window other than 7 days as theirs. */
	window_chosen?: boolean;
}

export interface SetupLanguages {
	languages?: string[];
	primary_language?: string;
}

export interface SetupDraftToken {
	token_canister_id?: string;
	symbol?: string;
	id?: string;
	existing?: string;
	decimals?: number;
	indexer_canister_id?: string;
	token_type?: string;
}

export type SetupDraftTokenValue = SetupDraftToken | string | null;

export interface SetupDraftBranding {
	logo?: boolean;
	logo_size?: number;
	background?: boolean;
	background_size?: number;
	colors?: { primary?: string };
}

/** A policy of the root department as department_set_policy takes it. */
export interface SetupRootPolicyValue {
	m: number;
	n: number;
	quorum?: number;
	veto?: string[];
	threshold_of?: 'cast' | 'eligible';
}

/** The root department's policy as setup_state gives it: whether, and by whom, it was decided, and in words. */
export interface SetupRootPolicy {
	department: string;
	policy: Partial<SetupRootPolicyValue> | null;
	decided: boolean;
	chosen_by: 'codex' | 'governance' | '';
	shown?: string;
	/** The realm's own rule, which decides the root's votes: its threshold (hundred-millionths) and its words. */
	realm_rule?: { threshold: number; words: string };
	/** Whether the policy as it stands decides by one officer (1 of 1, no quorum, no veto, not over the votes cast). */
	by_one?: boolean;
	/**
	 * Who could act as that officer once the realm has launched ("" for nobody): a holder of a seat in the root, or a
	 * user who holds every permission or one of the root's, through the admin profile, a root position's profile or a
	 * direct grant; never a controller of the canister, and never through the founder's setup profile, which the launch
	 * ends (api.setup.root_officer).
	 */
	officer?: string;
}

export interface SetupDraft {
	step?: SetupDraftStep;
	codex?: SetupCodexSelection;
	token?: SetupDraftTokenValue;
	branding?: SetupDraftBranding | null;
	identity?: SetupIdentity | null;
	languages?: SetupLanguages | null;
	governance?: SetupGovernance | null;
	/** The root's policy the founder picked, to send at the launch (department_set_policy); none: nothing sent. */
	root_policy?: SetupRootPolicyValue | null;
	/** The founder asked to launch with a root nobody could act for (setup_launch's empty_root). */
	empty_root?: boolean;
}

export type SetupLaunchStatus = 'idle' | 'running' | 'failed' | 'completed';
export type SetupLaunchStepStatus = 'pending' | 'running' | 'completed' | 'failed';

export interface SetupLaunchStep {
	name: string;
	status: SetupLaunchStepStatus;
	error: string | null;
}

export interface SetupLaunchState {
	status: SetupLaunchStatus;
	phase: string | null;
	steps: SetupLaunchStep[];
	updated_at: string | null;
}

/** A voting rule of the realm as it stands (``codex_status``'s ``governance.rules``), as governance_update takes it,
 * and who chose it: a codex, governance (in setup, the founder), or nobody (""). A quorum nobody decided has no value. */
export interface SetupVotingRule {
	value: number | null;
	chosen_by: 'codex' | 'governance' | '';
}

export interface SetupState {
	status: SetupLifecycleStatus;
	creator: string;
	is_caller_authorized: boolean;
	codex: SetupCodexSelection | null;
	token: Record<string, unknown> | null;
	branding: Record<string, unknown> | null;
	identity?: SetupIdentity | null;
	languages?: string[];
	primary_language?: string;
	draft?: SetupDraft | null;
	launch?: SetupLaunchState;
	realm_name?: string;
	realm_manifesto?: string;
	realm_welcome_message?: string;
	realm_token_canister_id?: string | null;
	/** The tokens the realm offers as its treasury token (``token_catalog``). */
	token_catalog?: SharedTokenOption[];
	/** The realm's voting rules as they stand, by name (voting_window, voting_threshold, voting_quorum); absent from a
	 * realm whose release does not show them. */
	voting_rules?: Record<string, SetupVotingRule>;
	/** The root department's policy (setup_state); absent from a realm whose release does not give it. */
	root_policy?: SetupRootPolicy;
}

export interface AvailableCodex {
	id: string;
	versions: string[];
	name?: string;
	description?: string;
	repository?: string;
}

export interface SetupActionResult {
	success: boolean;
	error?: string;
	resolved_version?: string;
	status?: string;
	setup_codex?: { package?: string; version?: string } | null;
	token?: { token_canister_id?: string; symbol?: string } | null;
}

export interface SetupDraftSaveBranding {
	logo_data_url?: string;
	background_data_url?: string;
	colors?: { primary?: string };
}

export type SetupDraftPartial = {
	step?: SetupDraftStep;
	codex?: SetupCodexSelection | null;
	token?: SetupDraftTokenValue;
	branding?: SetupDraftSaveBranding | null;
	identity?: SetupIdentity | null;
	languages?: SetupLanguages | null;
	governance?: SetupGovernance | null;
	root_policy?: SetupRootPolicyValue | null;
	empty_root?: boolean;
};

export interface SetupDraftSaveResult {
	success: boolean;
	draft?: SetupDraft;
	error?: string;
}

export interface SetupLaunchResult {
	success: boolean;
	launch?: SetupLaunchState;
	error?: string;
}
