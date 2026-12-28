<script lang="ts">
	import { DEFAULT_PRIMARY_COLOR } from '$lib/theme/brandingPrimary';
	import { onMount } from 'svelte';
	import { goto, replaceState } from '$app/navigation';
	import { hrefWithPreservedTestIdentityParams } from '$lib/test-identity-query.ts';
	import { browser } from '$app/environment';
	import { page } from '$app/state';
	import { Button, Heading, Input, Label, P, Spinner } from 'flowbite-svelte';
	import {
		LAUNCH_STATUS_POLL_MS,
		applySetupDraftToken,
		configureSetupToken,
		fetchSetupDraftAsset,
		fetchSetupLaunchStatus,
		fetchSetupState,
		pollSetupStatus,
		listAvailableCodices,
		codexVoting,
		saveSetupDraft,
		startSetupLaunch
	} from '$lib/setup/api';
	import { defaultCodexBranding, fetchCodexDescription, repositoryUrl } from '$lib/setup/codexDocs';
	import RootPolicyRow from '$lib/setup/RootPolicyRow.svelte';
	import { httpsOnly } from '$lib/outside-links';
	import type { AvailableCodex, SetupLaunchState, SetupState } from '$lib/setup/types';
	import {
		DEFAULT_QUORUM_PERCENT,
		LAUNCH_PHASES,
		canAdvanceFromCodexStep,
		founderLaunchError,
		founderRules,
		launchGovernance,
		rootChoiceOf,
		rootNobodyActs,
		rootPolicyBlocksLaunch,
		rootPolicyToSend,
		rootVoteThreshold,
		type RootChoice,
		type DeclaredVoting,
		canNavigateToWizardStep,
		codexDefaultsApply,
		holdsOwnImages,
		getCodexStepPrimaryLabel,
		getPreviousWizardStep,
		getWelcomeAdvanceStep,
		isCodexPrimaryActionDisabled,
		isSetupCatalogCodex,
		reconcileCodexVersion,
		resolveInitialWizardStep,
		applyDraftTokenDidPersist,
		founderConfigureTokenFromSetupState,
		resolveReviewTokenSymbol,
		resolveSelectedCodexVersion,
		shouldClearCodexAdvanceError,
		stepToUrlToken,
		type WizardStep
	} from '$lib/setup/wizardLogic';
	import { isEmbeddedInPortal, portalNavPush } from '$lib/portal-bridge';
	import { generateBrandingAssets } from '$lib/setup/brandingGenerate';
	import {
		CUSTOM_TOKEN_ID,
		configureTokenPayload,
		matchSharedToken,
		completeCatalogTokenDraft,
		tokenDraftFromChoice
	} from '$lib/setup/sharedTokens';
	import { lookupLedgerSymbol } from '$lib/setup/ledgerSymbol';
	import { fileToCompressedDataUrl, svgToRasterDataUrl, urlToCompressedDataUrl } from '$lib/utils/imageDataUrl';
	import { setupStateStore } from '$lib/stores/setupState';
	import {
		demoNoticeBody,
		realmManifesto,
		realmName,
		realmPrimaryLanguage,
		realmWelcomeMessage,
		testModeDemoNotice,
		testModeDisableMonetaryTokens
	} from '$lib/stores/realmInfo';
	import DemoNotice from '$lib/components/DemoNotice.svelte';
	import TokenChoiceList from '$lib/components/TokenChoiceList.svelte';
	import { isTokenChoiceSelectable } from '$lib/config/hostTestFlags';
	import PublicDashboardPreview from '$lib/setup/PublicDashboardPreview.svelte';
	import BrandingDropzone from '$lib/setup/BrandingDropzone.svelte';
	import { get } from 'svelte/store';
	import { _ } from 'svelte-i18n';
	import { LOCALE_CATALOG, localeLabel, normalizeLanguages } from '$lib/i18n/realmLocales';

	const WELCOME_MESSAGE_MAX = 1024;
	const MANIFESTO_MAX = 256;
	const TERMS_MAX = 20_000;
	const IDENTITY_DRAFT_DEBOUNCE_MS = 500;

	const steps: { id: WizardStep; labelKey: string; skippable: boolean }[] = [
		{ id: 'welcome', labelKey: 'setup.wizard.step_welcome', skippable: false },
		{ id: 'codex', labelKey: 'setup.wizard.step_codex', skippable: false },
		{ id: 'token', labelKey: 'setup.wizard.step_token', skippable: false },
		{ id: 'branding', labelKey: 'setup.wizard.step_branding', skippable: true },
		{ id: 'languages', labelKey: 'setup.wizard.step_languages', skippable: false },
		{ id: 'review', labelKey: 'setup.wizard.step_review', skippable: false }
	];

	const toolbarNativeClass =
		'text-center font-medium inline-flex items-center justify-center px-5 py-2.5 text-sm rounded-lg disabled:cursor-not-allowed disabled:opacity-50';
	const primaryButtonClass =
		'bg-primary-600 text-white hover:bg-primary-700';
	const secondaryButtonClass =
		'border border-gray-300 bg-white text-gray-700 hover:bg-gray-50 dark:border-gray-600 dark:bg-gray-800 dark:text-gray-200 dark:hover:bg-gray-700';

	let currentStep = $state<WizardStep>('welcome');
	let loading = $state(true);
	let busy = $state(false);
	let error = $state('');
	let setupState = $state<SetupState | null>(null);
	const tokenOptions = $derived(setupState?.token_catalog ?? []);
	let launchState = $state<SetupLaunchState | null>(null);
	let codices = $state<AvailableCodex[]>([]);
	let selectedCodexId = $state('');
	let selectedVersion = $state('');
	let resolvedCodexVersion = $state('');
	let tokenSymbol = $state('');
	let tokenCanisterId = $state('');
	let tokenIndexerId = $state('');
	let tokenChoice = $state('');
	let symbolLookupTimer: ReturnType<typeof setTimeout> | null = null;
	let symbolReading = $state(false);
	let primaryColor = $state(DEFAULT_PRIMARY_COLOR);
	let logoPreview = $state('');
	let backgroundPreview = $state('');
	let logoDataUrl = $state('');
	let backgroundDataUrl = $state('');
	let welcomeMessage = $state('');
	let manifesto = $state('');
	let terms = $state('');
	/** Days new realm-wide proposals stay open (7 unless the founder changes it; 0: open until decided). */
	let votingWindowDays = $state(7);
	// The voting rules the chosen codex declares (undefined: not read yet; null: its manifest could not be read). The
	// founder is asked for a quorum only when the codex declares none, and the window is sent only when the founder
	// changed it (``windowTouched``, here or in a saved draft) or the codex declares none.
	let codexRules = $state<DeclaredVoting | null | undefined>(undefined);
	let codexRulesAttempt = $state(0);
	let windowTouched = $state(false);
	// The quorum the founder already set in the realm, in an earlier launch attempt; it stands over the codex's.
	let founderQuorum = $state<number | null>(null);
	// The root department's policy (setup_state) and the founder's pick: nothing is picked for them.
	let rootPolicy = $state<SetupState['root_policy'] | null>(null);
	let rootChoice = $state<RootChoice | null>(null);
	let rootChoiceTouched = false;
	// A root of one officer nobody could fill or re-decide launches only when the founder ticks "empty root"
	let emptyRoot = $state(false);
	const rootNobody = $derived(rootNobodyActs(rootPolicy, rootChoice));
	const rootBlocked = $derived(rootPolicyBlocksLaunch(rootPolicy, rootChoice, emptyRoot));
	let quorumPercent = $state<number | null>(DEFAULT_QUORUM_PERCENT);
	// The quorum root votes will use: the realm-wide one (proposals.default_rule decides the root by realm_rule), as
	// the review above has it; null while the codex's is unknown.
	const rootVoteQuorum = $derived(
		founderQuorum !== null || (codexRules && codexRules.quorumPercent === null)
			? Number(quorumPercent)
			: codexRules
				? codexRules.quorumPercent
				: null
	);
	let welcomeMessageTouched = $state(false);
	let manifestoTouched = $state(false);
	let termsTouched = $state(false);
	let leftSetup = $state(false);
	let urlSynced = $state(false);
	let codexDescriptions = $state<Record<string, string>>({});
	let draftAssetsLoading = $state(false);
	let identityDraftTimer: ReturnType<typeof setTimeout> | null = null;
	let launchPollTimer: ReturnType<typeof setInterval> | null = null;
	let generatingBranding = $state(false);
	let brandingSource = $state<'generate' | 'upload'>('upload');
	let brandingBoundCodexId = $state('');
	let brandingCustomized = $state(false);
	/** The realm holds a logo or background this page did not take from a codex's defaults (the founder chose it,
	 * maybe in another browser): another codex's defaults never replace it. */
	let realmHoldsImages = $state(false);
	/** The codex default images this page applied, which a codex picked later may replace. */
	const appliedCodexDefaults = new Set<string>();
	let brandingApplyToken = 0;
	let brandingApplyInFlight: Promise<void> | null = null;
	let selectedLanguages = $state<string[]>(['en']);
	let primaryLanguage = $state('en');
	let noticeChecked = $state(false);
	let noticeConfirmed = $state(false);

	const NOTICE_STORAGE_KEY = 'realms.demo-notice.setup-accepted';

	const stepIndex = $derived(steps.findIndex((s) => s.id === currentStep));
	const isWelcomeStep = $derived(currentStep === 'welcome');
	const previousStep = $derived(getPreviousWizardStep(currentStep));
	const codexPrimaryLabel = $derived(getCodexStepPrimaryLabel(setupState, busy));
	const codexPrimaryDisabled = $derived(
		isCodexPrimaryActionDisabled(busy, selectedCodexId, selectedVersion, setupState)
	);
	const welcomeMessageOverLimit = $derived(welcomeMessage.length > WELCOME_MESSAGE_MAX);
	const manifestoOverLimit = $derived(manifesto.length > MANIFESTO_MAX);
	const termsOverLimit = $derived(terms.length > TERMS_MAX);
	const brandingTextInvalid = $derived(welcomeMessageOverLimit || manifestoOverLimit || termsOverLimit);
	const launchRunning = $derived(launchState?.status === 'running');
	const launchFailed = $derived(launchState?.status === 'failed');
	const launchCompleted = $derived(launchState?.status === 'completed');
	const launchIdle = $derived(!launchState || launchState.status === 'idle');
	const tokenContinueDisabled = $derived(
		busy ||
			!tokenChoice ||
			(tokenChoice === CUSTOM_TOKEN_ID &&
				(!tokenSymbol.trim() || !tokenCanisterId.trim() || !tokenIndexerId.trim()))
	);
	const summaryCodexPackage = $derived(
		setupState?.draft?.codex?.package || setupState?.codex?.package || selectedCodexId || ''
	);
	const summaryCodexName = $derived(
		codices.find((codex) => codex.id === summaryCodexPackage)?.name || summaryCodexPackage
	);
	const summaryCodexVersion = $derived(
		setupState?.draft?.codex?.version ||
			setupState?.codex?.version ||
			resolvedCodexVersion ||
			selectedVersion ||
			''
	);
	const summaryTokenSymbol = $derived(resolveReviewTokenSymbol(setupState));
	const selectedCodex = $derived(codices.find((codex) => codex.id === selectedCodexId) ?? null);
	const selectedCodexDescription = $derived(
		selectedCodex
			? (codexDescriptions[selectedCodex.id] ?? selectedCodex.description ?? '')
			: ''
	);
	const selectedCodexBranding = $derived(
		selectedCodexId ? defaultCodexBranding(selectedCodexId) : null
	);
	const languagesDraftValid = $derived(
		!('error' in normalizeLanguages(selectedLanguages, primaryLanguage))
	);
	const showNoticeGate = $derived($testModeDemoNotice && !noticeConfirmed);
	const summaryLanguages = $derived(
		(setupState?.draft?.languages?.languages as string[] | undefined) ||
			setupState?.languages ||
			selectedLanguages
	);
	const summaryPrimaryLanguage = $derived(
		(setupState?.draft?.languages?.primary_language as string | undefined) ||
			setupState?.primary_language ||
			primaryLanguage
	);
	const hasBrandingDraft = $derived(
		Boolean(
			setupState?.draft?.branding?.logo ||
				setupState?.draft?.branding?.background ||
				setupState?.draft?.branding?.colors?.primary ||
				logoDataUrl ||
				backgroundDataUrl ||
				welcomeMessage.trim() ||
				manifesto.trim() ||
				terms.trim()
		)
	);

	$effect(() => {
		if (shouldClearCodexAdvanceError(currentStep, error)) {
			error = '';
		}
	});

	$effect(() => {
		if (currentStep === 'branding' || currentStep === 'review') {
			void ensureDraftAssetsLoaded();
		}
	});

	// The review reads the voting rules the chosen codex declares: to show them, or to ask the founder for a quorum.
	$effect(() => {
		if (currentStep !== 'review' || !summaryCodexPackage || !summaryCodexVersion) return;
		void codexRulesAttempt; // "Try again" reads it once more
		const codex = { package: summaryCodexPackage, version: summaryCodexVersion };
		let current = true;
		codexRules = undefined;
		void codexVoting(codex)
			.catch(() => null)
			.then((rules) => {
				if (!current) return;
				codexRules = rules;
				// The window the codex declares (7 days when none), unless the founder changed it.
				if (rules && !windowTouched) votingWindowDays = rules.windowDays ?? 7;
			});
		return () => {
			current = false;
		};
	});

	function syncStepToUrl() {
		if (!browser || !urlSynced) return;
		const token = stepToUrlToken(currentStep);
		const url = new URL(page.url);
		if (url.searchParams.get('step') !== token) {
			url.searchParams.set('step', token);
			replaceState(url, page.state);
		}
		// replaceState does not fire afterNavigate, so the portal bar would
		// stay at /setup unless we push the query ourselves.
		if (isEmbeddedInPortal()) {
			const params = new URLSearchParams(url.search);
			params.delete('portal');
			params.delete('slug');
			const qs = params.toString();
			portalNavPush(`${url.pathname}${qs ? `?${qs}` : ''}`, { replace: true });
		}
	}

	function navigateToStep(step: WizardStep) {
		currentStep = step;
		error = '';
		syncStepToUrl();
	}

	function applyInitialStepFromState(state: SetupState) {
		const step = resolveInitialWizardStep(state, page.url.searchParams.get('step'));
		currentStep = step;
	}

	function latestVersion(codex: AvailableCodex): string {
		return codex.versions[codex.versions.length - 1] ?? '';
	}

	/** The codex's repository, as it names it when that is an https address, else the official one. */
	function codexRepositoryHref(codex: AvailableCodex): string {
		return httpsOnly(codex.repository) || repositoryUrl(codex.id);
	}

	function resolveWelcomeFromState(state: SetupState): string {
		if (typeof state.draft?.identity?.welcome_message === 'string') {
			return state.draft.identity.welcome_message;
		}
		const branding = state.branding as Record<string, unknown> | null;
		if (typeof state.identity?.welcome_message === 'string') {
			return state.identity.welcome_message;
		}
		if (typeof branding?.welcome_message === 'string') {
			return branding.welcome_message;
		}
		if (typeof state.realm_welcome_message === 'string') {
			return state.realm_welcome_message;
		}
		return get(realmWelcomeMessage);
	}

	function resolveManifestoFromState(state: SetupState): string {
		if (typeof state.draft?.identity?.manifesto === 'string') {
			return state.draft.identity.manifesto;
		}
		const branding = state.branding as Record<string, unknown> | null;
		if (typeof state.identity?.manifesto === 'string') {
			return state.identity.manifesto;
		}
		if (typeof branding?.manifesto === 'string') {
			return branding.manifesto;
		}
		if (typeof state.realm_manifesto === 'string') {
			return state.realm_manifesto;
		}
		return get(realmManifesto);
	}

	function applySetupState(state: SetupState) {
		setupState = state;
		if (state.launch) {
			launchState = state.launch;
		}

		const codex = state.draft?.codex ?? state.codex;
		if (codex?.package && codex?.version) {
			selectedCodexId = codex.package;
			selectedVersion = codex.version;
			resolvedCodexVersion = codex.version;
		}

		const token = state.draft?.token ?? state.token;
		if (token) {
			if (typeof token === 'string') {
				tokenSymbol = token.trim();
			} else {
				if (typeof token.symbol === 'string') {
					tokenSymbol = token.symbol;
				}
				if (typeof token.token_canister_id === 'string') {
					tokenCanisterId = token.token_canister_id;
				}
				if (typeof token.indexer_canister_id === 'string') {
					tokenIndexerId = token.indexer_canister_id;
				}
				if (typeof token.id === 'string' && !tokenSymbol) {
					tokenSymbol = token.id;
				}
				if (typeof token.existing === 'string') {
					tokenSymbol = token.existing;
				}
			}
			syncTokenChoice();
		}

		const branding = state.draft?.branding ?? state.branding;
		const colors = branding?.colors as { primary?: string } | undefined;
		if (colors?.primary) primaryColor = colors.primary;
		// The realm holds the images from the moment the founder saved them; this browser may have none of them
		// (another origin, or the portal's frame). An image picked here and not saved yet stays.
		const realmBranding = state.branding;
		realmHoldsImages = holdsOwnImages(
			[realmBranding?.logo_data_url, realmBranding?.background_data_url],
			appliedCodexDefaults
		);
		if (!logoDataUrl && typeof realmBranding?.logo_data_url === 'string') {
			logoPreview = realmBranding.logo_data_url;
			logoDataUrl = realmBranding.logo_data_url;
		}
		if (!backgroundDataUrl && typeof realmBranding?.background_data_url === 'string') {
			backgroundPreview = realmBranding.background_data_url;
			backgroundDataUrl = realmBranding.background_data_url;
		}
		if (branding && (logoDataUrl || backgroundDataUrl)) {
			brandingBoundCodexId = state.draft?.codex?.package || selectedCodexId;
			brandingCustomized = true;
		}

		if (!welcomeMessageTouched) {
			welcomeMessage = resolveWelcomeFromState(state);
		}
		if (!manifestoTouched) {
			manifesto = resolveManifestoFromState(state);
		}
		if (!termsTouched) {
			terms = state.draft?.identity?.terms ?? state.identity?.terms ?? '';
		}
		const draftGovernance = state?.draft?.governance;
		const draftWindow = draftGovernance?.voting_window;
		if (typeof draftWindow === 'number') {
			votingWindowDays = draftWindow / 86400;
			windowTouched = windowTouched || (draftGovernance?.window_chosen ?? draftWindow !== 7 * 86400);
		}
		const draftQuorum = state?.draft?.governance?.voting_quorum;
		if (typeof draftQuorum === 'number') quorumPercent = draftQuorum / 1_000_000;
		rootPolicy = state?.root_policy ?? null;
		if (!rootChoiceTouched) {
			// A policy the founder decided earlier is their pick again; one set otherwise (the API) is left alone.
			rootChoice =
				rootPolicy?.decided && rootPolicy.chosen_by === 'governance' ? rootChoiceOf(rootPolicy.policy) : null;
		}
		// What the founder already set in the realm stands over what the codex declares: the review shows it.
		const founder = founderRules(state?.voting_rules);
		founderQuorum = founder.quorumPercent;
		if (founder.quorumPercent !== null) quorumPercent = founder.quorumPercent;
		if (founder.windowDays !== null) {
			votingWindowDays = founder.windowDays;
			windowTouched = true;
		}

		const draftLanguages = state.draft?.languages;
		const enabled =
			(Array.isArray(draftLanguages?.languages) && draftLanguages.languages) ||
			(Array.isArray(state.identity?.languages) && state.identity.languages) ||
			(Array.isArray(state.languages) && state.languages) ||
			null;
		const primary =
			(typeof draftLanguages?.primary_language === 'string' && draftLanguages.primary_language) ||
			(typeof state.identity?.primary_language === 'string' && state.identity.primary_language) ||
			(typeof state.primary_language === 'string' && state.primary_language) ||
			'';
		if (enabled && enabled.length > 0) {
			selectedLanguages = [...enabled];
			primaryLanguage = primary && enabled.includes(primary) ? primary : enabled[0];
		}
	}

	async function loadCodexDescriptions(available: AvailableCodex[]) {
		const entries = await Promise.all(
			available.map(async (codex) => {
				const description = await fetchCodexDescription(codex.id, codex.description ?? '');
				return [codex.id, description] as const;
			})
		);
		codexDescriptions = Object.fromEntries(entries);
	}

	async function ensureDraftAssetsLoaded() {
		const branding = setupState?.draft?.branding;
		if (!branding || draftAssetsLoading) return;
		const needsLogo = Boolean(branding.logo) && !logoDataUrl;
		const needsBackground = Boolean(branding.background) && !backgroundDataUrl;
		if (!needsLogo && !needsBackground) return;

		draftAssetsLoading = true;
		try {
			if (needsLogo) {
				const url = await fetchSetupDraftAsset('logo');
				if (url) {
					logoDataUrl = url;
					logoPreview = url;
				}
			}
			if (needsBackground) {
				const url = await fetchSetupDraftAsset('background');
				if (url) {
					backgroundDataUrl = url;
					backgroundPreview = url;
				}
			}
		} catch {
			// ignore transient asset fetch errors
		} finally {
			draftAssetsLoading = false;
		}
	}

	async function persistDraft(
		partial: Parameters<typeof saveSetupDraft>[0],
		options?: { refresh?: boolean }
	): Promise<boolean> {
		const result = await saveSetupDraft(partial);
		if (!result.success) {
			error = result.error || 'Could not save setup draft';
			return false;
		}
		if (result.draft && setupState) {
			setupState = { ...setupState, draft: result.draft };
		}
		if (options?.refresh !== false) {
			const refreshed = await fetchSetupState();
			applySetupState(refreshed);
		}
		return true;
	}

	function scheduleIdentityDraftSave() {
		if (identityDraftTimer) clearTimeout(identityDraftTimer);
		identityDraftTimer = setTimeout(() => {
			void persistDraft(
				{
					identity: {
						welcome_message: welcomeMessage.trim(),
						manifesto: manifesto.trim(),
						terms: terms.trim()
					}
				},
				{ refresh: false }
			);
		}, IDENTITY_DRAFT_DEBOUNCE_MS);
	}

	function stopLaunchPolling() {
		if (launchPollTimer) {
			clearInterval(launchPollTimer);
			launchPollTimer = null;
		}
	}

	async function pollLaunchStatus() {
		try {
			const launch = await fetchSetupLaunchStatus();
			launchState = launch;
			if (launch.status === 'completed') {
				stopLaunchPolling();
			} else if (launch.status === 'failed') {
				stopLaunchPolling();
			}
		} catch {
			// ignore transient poll errors
		}
	}

	function startLaunchPolling() {
		stopLaunchPolling();
		launchPollTimer = setInterval(() => {
			void pollLaunchStatus();
		}, LAUNCH_STATUS_POLL_MS);
	}

	async function loadWizard() {
		loading = true;
		error = '';
		try {
			const [state, available] = await Promise.all([fetchSetupState(), listAvailableCodices()]);
			if (state.status !== 'setup') {
				applySetupState(state);
				launchState = {
					...(state.launch || { phase: null, steps: [], updated_at: null }),
					status: 'completed'
				};
				currentStep = 'review';
				return;
			}
			if (!state.is_caller_authorized) {
				await setupStateStore.refresh();
				return;
			}
			codices = available.filter((codex) => isSetupCatalogCodex(codex.id));
			applySetupState(state);
			void loadCodexDescriptions(available);
			if (!selectedCodexId && codices.length > 0) {
				selectedCodexId = codices[0].id;
				selectedVersion = latestVersion(codices[0]);
			} else {
				const codex = codices.find((c) => c.id === selectedCodexId);
				if (codex) {
					const savedVersion =
						state.draft?.codex?.version || state.codex?.version || selectedVersion;
					selectedVersion = reconcileCodexVersion(
						codex.versions,
						selectedVersion,
						savedVersion,
						latestVersion
					);
				}
			}
			applyInitialStepFromState(state);
			if (!logoDataUrl || !backgroundDataUrl) {
				void applyCodexDefaultBranding(selectedCodexId);
			}
			if (state.launch?.status === 'running') {
				startLaunchPolling();
			}
		} catch (e) {
			error = e instanceof Error ? e.message : 'Failed to load setup wizard';
		} finally {
			urlSynced = true;
			syncStepToUrl();
			loading = false;
		}
	}

	async function handleWelcomeContinue() {
		busy = true;
		error = '';
		try {
			const ok = await persistDraft({ step: 'codex' });
			if (!ok) return;
			navigateToStep(getWelcomeAdvanceStep());
		} catch (e) {
			error = e instanceof Error ? e.message : 'Could not save setup draft';
		} finally {
			busy = false;
		}
	}

	function currentBrandingDraft() {
		const branding: {
			logo_data_url?: string;
			background_data_url?: string;
			colors?: { primary?: string };
		} = {};
		if (logoDataUrl) branding.logo_data_url = logoDataUrl;
		if (backgroundDataUrl) branding.background_data_url = backgroundDataUrl;
		if (primaryColor.trim()) branding.colors = { primary: primaryColor.trim() };
		return branding;
	}

	async function applyCodexDefaultBranding(codexId: string) {
		if (
			!codexDefaultsApply({
				codexId,
				boundCodexId: brandingBoundCodexId,
				customized: brandingCustomized,
				hasLogo: Boolean(logoDataUrl),
				hasBackground: Boolean(backgroundDataUrl),
				realmHoldsImages
			})
		)
			return;

		const urls = defaultCodexBranding(codexId);
		if (!urls) return;

		logoPreview = urls.logo;
		backgroundPreview = urls.background;

		const token = ++brandingApplyToken;
		const work = (async () => {
			try {
				const [logo, background] = await Promise.all([
					urlToCompressedDataUrl(urls.logo),
					urlToCompressedDataUrl(urls.background)
				]);
				if (token !== brandingApplyToken || selectedCodexId !== codexId) return;
				appliedCodexDefaults.add(logo);
				appliedCodexDefaults.add(background);
				logoDataUrl = logo;
				logoPreview = logo;
				backgroundDataUrl = background;
				backgroundPreview = background;
				brandingBoundCodexId = codexId;
				brandingCustomized = false;
			} catch (e) {
				if (token !== brandingApplyToken) return;
				console.debug('codex default branding fetch failed:', e);
			}
		})();
		brandingApplyInFlight = work;
		await work;
	}

	async function handleCodexContinue() {
		const versionToSave = resolveSelectedCodexVersion(selectedVersion, setupState);
		if (!selectedCodexId || !versionToSave) {
			error = 'Choose a codex and version';
			return;
		}
		selectedVersion = versionToSave;

		busy = true;
		error = '';
		try {
			if (brandingApplyInFlight) await brandingApplyInFlight;
			const branding = currentBrandingDraft();
			if (canAdvanceFromCodexStep(setupState) && setupState?.draft?.codex?.package === selectedCodexId &&
				setupState?.draft?.codex?.version === versionToSave &&
				setupState?.draft?.step &&
				['token', 'branding', 'languages', 'review'].includes(setupState.draft.step)) {
				if (branding.logo_data_url || branding.background_data_url) {
					const ok = await persistDraft({ branding });
					if (!ok) return;
				}
				navigateToStep('token');
				return;
			}

			const ok = await persistDraft({
				step: 'token',
				codex: {
					package: selectedCodexId,
					version: versionToSave
				},
				branding
			});
			if (!ok) return;
			resolvedCodexVersion = versionToSave;
			navigateToStep('token');
		} catch (e) {
			error = e instanceof Error ? e.message : 'Could not save codex draft';
		} finally {
			busy = false;
		}
	}

	function syncTokenChoice() {
		if (!tokenSymbol && !tokenCanisterId && !tokenIndexerId) return;
		const matched = matchSharedToken(tokenOptions, {
			symbol: tokenSymbol,
			token_canister_id: tokenCanisterId
		});
		tokenChoice = matched?.id ?? CUSTOM_TOKEN_ID;
	}

	function scheduleSymbolLookup() {
		tokenSymbol = '';
		if (symbolLookupTimer) clearTimeout(symbolLookupTimer);
		const ledger = tokenCanisterId.trim();
		symbolReading = ledger.endsWith('-cai');
		if (!symbolReading) return;
		symbolLookupTimer = setTimeout(async () => {
			try {
				const symbol = await lookupLedgerSymbol(ledger);
				if (tokenCanisterId.trim() !== ledger) return;
				tokenSymbol = symbol;
				error = '';
			} catch (e) {
				if (tokenCanisterId.trim() !== ledger) return;
				tokenSymbol = '';
				error = e instanceof Error ? e.message : 'Could not read the ledger symbol';
			} finally {
				if (tokenCanisterId.trim() === ledger) symbolReading = false;
			}
		}, 400);
	}

	async function handleTokenSave() {
		const token = completeCatalogTokenDraft(
			tokenDraftFromChoice(
				tokenChoice,
				{
					symbol: tokenSymbol,
					token_canister_id: tokenCanisterId,
					indexer_canister_id: tokenIndexerId
				},
				tokenOptions
			),
			tokenOptions
		);
		const payload = configureTokenPayload(token, tokenOptions);
		if (!payload) {
			error = 'Choose a token, or enter a ledger and an index canister';
			return;
		}
		busy = true;
		error = '';
		try {
			// save_draft is the leftover-safe path that already runs on Valencia.
			// It now writes realm.token_canister_id. Then call the new Candid
			// setup_apply_draft_token (leftover cannot intercept that name).
			const ok = await persistDraft({ step: 'branding', token });
			if (!ok) return;
			const persisted = await applyAndConfirmDraftToken(String(payload.token_canister_id));
			if (!persisted) return;
			const applied = await configureSetupToken(payload);
			if (!applied.success) {
				error = applied.error || 'Could not apply treasury ledger';
			}
			tokenSymbol = String(token?.symbol || payload.symbol || '');
			tokenCanisterId = String(payload.token_canister_id);
			navigateToStep('branding');
		} catch (e) {
			error = e instanceof Error ? e.message : 'Could not save token draft';
		} finally {
			busy = false;
		}
	}

	function selectTokenChoice(id: string) {
		const monetary = tokenOptions.find((t) => t.id === id)?.monetary ?? false;
		if (!isTokenChoiceSelectable(monetary, $testModeDisableMonetaryTokens)) return;
		tokenChoice = id;
		if (id === CUSTOM_TOKEN_ID) {
			tokenSymbol = '';
			tokenCanisterId = '';
			tokenIndexerId = '';
			return;
		}
		const token = tokenDraftFromChoice(id, { symbol: '', token_canister_id: '' }, tokenOptions);
		if (!token) return;
		tokenSymbol = String(token.symbol);
		tokenCanisterId = String(token.token_canister_id || '');
		tokenIndexerId = String(token.indexer_canister_id || '');
	}

	function brandingTextError(): string {
		if (welcomeMessageOverLimit) return `Welcome message must be ${WELCOME_MESSAGE_MAX} characters or fewer`;
		if (manifestoOverLimit) return `Manifesto must be ${MANIFESTO_MAX} characters or fewer`;
		return `Terms must be ${TERMS_MAX} characters or fewer`;
	}

	async function handleBrandingSave() {
		if (brandingTextInvalid) {
			error = brandingTextError();
			return;
		}

		busy = true;
		error = '';
		try {
			const ok = await persistDraft({
				step: 'languages',
				branding: currentBrandingDraft(),
				identity: {
					welcome_message: welcomeMessage.trim(),
					manifesto: manifesto.trim(),
					terms: terms.trim()
				}
			});
			if (!ok) return;
			navigateToStep('languages');
		} catch (e) {
			error = e instanceof Error ? e.message : 'Could not save branding draft';
		} finally {
			busy = false;
		}
	}

	async function handleLanguagesSave() {
		const normalized = normalizeLanguages(selectedLanguages, primaryLanguage);
		if ('error' in normalized) {
			error = $_('setup.wizard.primary_must_be_enabled');
			return;
		}
		selectedLanguages = normalized.languages;
		primaryLanguage = normalized.primary;
		busy = true;
		error = '';
		try {
			const ok = await persistDraft({
				step: 'review',
				languages: {
					languages: selectedLanguages,
					primary_language: primaryLanguage
				}
			});
			if (!ok) return;
			navigateToStep('review');
		} catch (e) {
			error = e instanceof Error ? e.message : 'Could not save languages draft';
		} finally {
			busy = false;
		}
	}

	function toggleLanguage(id: string) {
		if (selectedLanguages.includes(id)) {
			if (selectedLanguages.length === 1) return;
			selectedLanguages = selectedLanguages.filter((item) => item !== id);
			if (!selectedLanguages.includes(primaryLanguage)) {
				primaryLanguage = selectedLanguages[0];
			}
			return;
		}
		selectedLanguages = [...selectedLanguages, id];
	}

	async function handleBrandingSkip() {
		busy = true;
		error = '';
		try {
			const ok = await persistDraft({
				step: 'languages',
				branding: currentBrandingDraft(),
				identity: {
					welcome_message: welcomeMessage.trim(),
					manifesto: manifesto.trim(),
					terms: terms.trim()
				}
			});
			if (!ok) return;
			navigateToStep('languages');
		} catch (e) {
			error = e instanceof Error ? e.message : 'Could not save branding draft';
		} finally {
			busy = false;
		}
	}

	async function applyAndConfirmDraftToken(expectedLedger: string): Promise<boolean> {
		const expected = expectedLedger.trim();
		if (!expected) {
			error = 'Could not apply treasury ledger';
			return false;
		}
		let draftApplied;
		try {
			draftApplied = await applySetupDraftToken();
		} catch (e) {
			error = e instanceof Error ? e.message : 'Could not apply treasury ledger';
			return false;
		}
		if (!draftApplied.success) {
			error = draftApplied.error || 'Could not apply treasury ledger';
			return false;
		}
		let refreshed: SetupState;
		try {
			refreshed = await fetchSetupState();
		} catch {
			error = 'Could not apply treasury ledger';
			return false;
		}
		applySetupState(refreshed);
		if (!applyDraftTokenDidPersist(expected, draftApplied, refreshed)) {
			error = 'Could not apply treasury ledger';
			return false;
		}
		return true;
	}

	async function handleLaunch() {
		if (brandingTextInvalid) {
			error = brandingTextError();
			return;
		}
		busy = true;
		error = '';
		try {
			const reviewSymbol = resolveReviewTokenSymbol(setupState);
			const payload = founderConfigureTokenFromSetupState(setupState);
			const expectedLedger = String(payload?.token_canister_id || '').trim();
			if (reviewSymbol && !expectedLedger) {
				error = 'Choose a token, or enter a custom symbol and ledger canister';
				return;
			}
			if (!expectedLedger) {
				error = 'Choose a treasury token before launching';
				return;
			}
			const completedToken = completeCatalogTokenDraft(
				setupState?.draft?.token ?? setupState?.token,
				tokenOptions
			);
			if (completedToken) {
				const saved = await persistDraft({ token: completedToken }, { refresh: false });
				if (!saved) return;
			}
			const normalized = normalizeLanguages(selectedLanguages, primaryLanguage);
			if (!('error' in normalized)) {
				await persistDraft(
					{
						languages: {
							languages: normalized.languages,
							primary_language: normalized.primary
						}
					},
					{ refresh: false }
				);
			}
			const rules =
				codexRules !== undefined
					? codexRules
					: await codexVoting({ package: summaryCodexPackage, version: summaryCodexVersion }).catch(() => null);
			const launch = launchGovernance({
				days: votingWindowDays,
				quorumPercent,
				declared: rules,
				windowTouched,
				quorumChosen: founderQuorum !== null
			});
			if ('error' in launch) {
				error = launch.error;
				return;
			}
			await persistDraft(
				{
					governance: launch.governance,
					root_policy: rootPolicyToSend(rootPolicy, rootChoice),
					empty_root: emptyRoot && rootNobody
				},
				{ refresh: false }
			);
			const result = await startSetupLaunch();
			if (!result.success) {
				error = result.error || 'Could not start launch';
				return;
			}
			if (result.launch) {
				launchState = result.launch;
			}
			startLaunchPolling();
			void pollLaunchStatus();
		} catch (e) {
			error = e instanceof Error ? e.message : 'Could not start launch';
		} finally {
			busy = false;
		}
	}

	// Not '/': it sends a member (the founder, once launched) to their own dashboard.
	// The gate brings a realm it still knows as in setup back here, so it reads the realm again first.
	async function goToPublicDashboard() {
		leftSetup = true;
		await setupStateStore.refresh().catch(() => {});
		void goto(hrefWithPreservedTestIdentityParams(window.location.search, '/extensions/public_dashboard'), {
			replaceState: true
		});
	}

	async function generateBrandingFromIdentity() {
		generatingBranding = true;
		error = '';
		try {
			const assets = generateBrandingAssets({
				realmName: $realmName || 'Realm',
				manifesto
			});
			// The realm's website takes raster images only (its tab icon and the portal's realm card read them there).
			const [logo, background] = await Promise.all([
				svgToRasterDataUrl(assets.logoDataUrl, { width: 512, height: 512 }),
				svgToRasterDataUrl(assets.backgroundDataUrl, { width: 1600, height: 900 })
			]);
			logoDataUrl = logo;
			logoPreview = logo;
			backgroundDataUrl = background;
			backgroundPreview = background;
			primaryColor = assets.primaryColor;
			brandingCustomized = true;
			brandingBoundCodexId = selectedCodexId;
		} catch (e) {
			error = e instanceof Error ? e.message : 'Could not generate branding';
		} finally {
			generatingBranding = false;
		}
	}

	async function onLogoFile(file: File) {
		try {
			logoDataUrl = await fileToCompressedDataUrl(file);
			logoPreview = logoDataUrl;
			brandingCustomized = true;
			brandingBoundCodexId = selectedCodexId;
			error = '';
		} catch (e) {
			error = e instanceof Error ? e.message : 'Could not process logo';
		}
	}

	async function onBackgroundFile(file: File) {
		try {
			backgroundDataUrl = await fileToCompressedDataUrl(file);
			backgroundPreview = backgroundDataUrl;
			brandingCustomized = true;
			brandingBoundCodexId = selectedCodexId;
			error = '';
		} catch (e) {
			error = e instanceof Error ? e.message : 'Could not process background';
		}
	}

	function goToStep(step: WizardStep) {
		const navigation = canNavigateToWizardStep(currentStep, step, setupState);
		if (!navigation.allowed) {
			if (navigation.showError && navigation.errorMessage) {
				error = navigation.errorMessage;
			}
			return;
		}
		navigateToStep(step);
	}

	function goBack() {
		const previous = getPreviousWizardStep(currentStep);
		if (!previous) return;
		navigateToStep(previous);
	}

	function skipStep() {
		const step = steps[stepIndex];
		if (!step?.skippable) return;
		if (currentStep === 'branding') {
			void handleBrandingSkip();
		}
	}

	function launchStepStatus(name: string): string {
		return launchState?.steps.find((step) => step.name === name)?.status ?? 'pending';
	}

	function launchStepError(name: string): string | null {
		return launchState?.steps.find((step) => step.name === name)?.error ?? null;
	}

	function confirmNotice() {
		if (!noticeChecked) return;
		noticeConfirmed = true;
		if (browser) {
			try {
				sessionStorage.setItem(NOTICE_STORAGE_KEY, '1');
			} catch {
				// ignore quota / private mode
			}
		}
	}

	onMount(() => {
		if (!browser) return;
		try {
			noticeConfirmed = sessionStorage.getItem(NOTICE_STORAGE_KEY) === '1';
		} catch {
			noticeConfirmed = false;
		}
		void loadWizard();
		const timer = setInterval(async () => {
			if (leftSetup) return;
			try {
				const state = await pollSetupStatus();
				if (state.status !== 'setup') {
					void goToPublicDashboard();
					return;
				}
				if (state.launch) {
					launchState = state.launch;
					if (state.launch.status === 'running' && !launchPollTimer) {
						startLaunchPolling();
					}
				}
			} catch {
				// ignore transient poll errors
			}
		}, 8000);
		return () => {
			clearInterval(timer);
			stopLaunchPolling();
			if (identityDraftTimer) clearTimeout(identityDraftTimer);
		};
	});
</script>

<svelte:head>
	<title>{$_('setup.wizard.document_title', { values: { name: $realmName || $_('setup.wizard.unnamed_realm') } })}</title>
</svelte:head>

<div class="setup-wizard" class:setup-wizard--welcome={isWelcomeStep && !showNoticeGate}>
	{#if showNoticeGate}
		<div class="setup-wizard__shell">
			<DemoNotice
				bodies={$demoNoticeBody}
				primaryLanguage={$realmPrimaryLanguage || primaryLanguage}
				bind:accepted={noticeChecked}
			/>
			<div class="mt-4">
				<Button
					color="none"
					class={primaryButtonClass}
					disabled={!noticeChecked}
					onclick={confirmNotice}
				>
					{$_('setup.wizard.continue')}
				</Button>
			</div>
		</div>
	{:else}
	{#if isWelcomeStep}
		<div class="setup-wizard__ambient" aria-hidden="true">
			<span class="setup-wizard__ambient-glow"></span>
			<span class="setup-wizard__ambient-grid"></span>
			<svg class="setup-wizard__ambient-rings" viewBox="0 0 600 600">
				<g class="setup-wizard__ambient-spin">
					<polygon points="570,300 435,533.8 165,533.8 30,300 165,66.2 435,66.2" />
					<circle cx="300" cy="300" r="248" />
					<line x1="30" y1="300" x2="570" y2="300" />
					<line x1="165" y1="66.2" x2="435" y2="533.8" />
				</g>
				<g class="setup-wizard__ambient-spin setup-wizard__ambient-spin--reverse">
					<polygon points="473.2,400 300,500 126.8,400 126.8,200 300,100 473.2,200" />
					<circle cx="300" cy="300" r="176" />
					<line x1="300" y1="30" x2="300" y2="570" />
					<line x1="165" y1="533.8" x2="435" y2="66.2" />
				</g>
				<g class="setup-wizard__ambient-spin setup-wizard__ambient-spin--slow">
					<rect x="148" y="148" width="304" height="304" />
					<circle cx="300" cy="300" r="118" />
					<polygon points="300,62 538,300 300,538 62,300" />
				</g>
				<g class="setup-wizard__ambient-spin setup-wizard__ambient-spin--slow-reverse">
					<polygon points="512,212 388,512 88,388 212,88" />
					<circle cx="300" cy="300" r="300" />
					<line x1="88" y1="88" x2="512" y2="512" />
					<line x1="512" y1="88" x2="88" y2="512" />
				</g>
			</svg>
		</div>
	{/if}
	<div class="setup-wizard__shell" class:setup-wizard__shell--welcome={isWelcomeStep}>
		{#if !isWelcomeStep}
			<header class="setup-wizard__header">
				<img src="/images/logo_sphere_only.svg" alt="" class="setup-wizard__mark" />
				<div>
					<p class="setup-wizard__eyebrow">{$_('setup.wizard.eyebrow')}</p>
					<Heading tag="h1" class="setup-wizard__title">
						{$_('setup.wizard.configure', { values: { name: $realmName || $_('setup.wizard.unnamed_realm') } })}
					</Heading>
				</div>
			</header>

			<nav class="setup-wizard__steps" aria-label={$_('setup.wizard.steps_label')}>
				{#each steps as step, index (step.id)}
					<div class="setup-wizard__step-unit">
						{#if index > 0}
							<span
								class="setup-wizard__step-rail"
								class:setup-wizard__step-rail--done={index <= stepIndex}
								aria-hidden="true"
							></span>
						{/if}
						<button
							type="button"
							class="setup-wizard__step"
							class:setup-wizard__step--active={step.id === currentStep}
							class:setup-wizard__step--done={index < stepIndex}
							class:setup-wizard__step--pending={index > stepIndex}
							aria-current={step.id === currentStep ? 'step' : undefined}
							onclick={() => goToStep(step.id)}
						>
							<span class="setup-wizard__step-index">
								{#if index < stepIndex}
									<svg viewBox="0 0 16 16" aria-hidden="true">
										<path
											d="M3.5 8.5 6.5 11.5 12.5 4.5"
											fill="none"
											stroke="currentColor"
											stroke-width="1.8"
											stroke-linecap="round"
											stroke-linejoin="round"
										/>
									</svg>
								{:else}
									{index + 1}
								{/if}
							</span>
							<span class="setup-wizard__step-label">{$_(step.labelKey)}</span>
						</button>
					</div>
				{/each}
			</nav>
			{#if !loading}
				<div class="setup-wizard__actions setup-wizard__actions--toolbar">
					{#if previousStep && !(currentStep === 'review' && launchRunning)}
						<Button color="none" class={secondaryButtonClass} disabled={busy} onclick={goBack}>
							{$_('setup.wizard.back')}
						</Button>
					{/if}
					{#if currentStep === 'branding'}
						<Button color="none" class={secondaryButtonClass} disabled={busy} onclick={skipStep}>
							{$_('setup.wizard.skip')}
						</Button>
					{/if}
					{#if currentStep === 'codex'}
						<Button
							color="none"
							class={primaryButtonClass}
							disabled={codexPrimaryDisabled}
							onclick={handleCodexContinue}
						>
							{busy ? $_('setup.wizard.continuing') : $_('setup.wizard.continue')}
						</Button>
					{:else if currentStep === 'token'}
						<Button
							color="none"
							class={primaryButtonClass}
							disabled={tokenContinueDisabled}
							onclick={handleTokenSave}
						>
							{busy ? $_('setup.wizard.continuing') : $_('setup.wizard.continue')}
						</Button>
					{:else if currentStep === 'branding'}
						<Button
							color="none"
							class={primaryButtonClass}
							disabled={busy || brandingTextInvalid}
							onclick={handleBrandingSave}
						>
							{busy ? $_('setup.wizard.continuing') : $_('setup.wizard.continue')}
						</Button>
					{:else if currentStep === 'languages'}
						<Button
							color="none"
							class={primaryButtonClass}
							disabled={busy || !languagesDraftValid}
							onclick={handleLanguagesSave}
						>
							{busy ? $_('setup.wizard.continuing') : $_('setup.wizard.continue')}
						</Button>
					{:else if currentStep === 'review'}
						{#if launchFailed}
							<button
								type="button"
								class="{toolbarNativeClass} {primaryButtonClass}"
								style={primaryColor ? `background:${primaryColor};border-color:${primaryColor}` : ''}
								disabled={busy}
								onclick={handleLaunch}
							>
								{busy ? $_('setup.wizard.launch_retrying') : $_('setup.wizard.launch_retry')}
							</button>
						{:else if launchCompleted}
							<button
								type="button"
								class="{toolbarNativeClass} {primaryButtonClass}"
								style={primaryColor ? `background:${primaryColor};border-color:${primaryColor}` : ''}
								onclick={goToPublicDashboard}
							>
								{$_('setup.wizard.launch_open_dashboard')}
							</button>
						{:else if launchRunning}
							<Button color="none" class={primaryButtonClass} disabled>{$_('setup.wizard.launching')}</Button>
						{:else}
							<button
								type="button"
								class="{toolbarNativeClass} {primaryButtonClass}"
								style={primaryColor ? `background:${primaryColor};border-color:${primaryColor}` : ''}
								disabled={busy || !summaryCodexPackage || !!rootBlocked}
								title={rootBlocked
									? rootNobody
										? $_('setup.wizard.launch_blocked_empty_root', {
												values: { department: rootPolicy?.department ?? '' }
											})
										: $_('setup.wizard.review_root_policy_choose')
									: undefined}
								onclick={handleLaunch}
							>
								{busy ? $_('setup.wizard.launch_starting') : $_('setup.wizard.launch_start')}
							</button>
							{#if rootBlocked && rootNobody}
								<p class="setup-wizard__launch-blocked" role="note" data-testid="launch-blocked-empty-root">
									{$_('setup.wizard.launch_blocked_empty_root', {
										values: { department: rootPolicy?.department ?? '' }
									})}
								</p>
							{/if}
						{/if}
					{/if}
				</div>
			{/if}
		{/if}

		{#if loading}
			<div class="setup-wizard__loading" role="status">
				<Spinner size="5" aria-hidden="true" />
				<span>{$_('setup.wizard.loading')}</span>
			</div>
		{:else}
			{#if error}
				<div class="setup-wizard__error" role="alert">{error}</div>
			{/if}

			{#key currentStep}
			{#if currentStep === 'welcome'}
				<section class="setup-wizard__panel setup-wizard__panel--welcome setup-wizard__hero">
					<h1 class="setup-wizard__hero-title">
						{$realmName || $_('setup.wizard.unnamed_realm')}
					</h1>
					<p class="setup-wizard__hero-lead">
						{$_('setup.wizard.founding_line')}
					</p>
					<div class="setup-wizard__actions setup-wizard__actions--welcome">
						<button
							type="button"
							class="setup-wizard__hero-cta"
							disabled={busy}
							onclick={handleWelcomeContinue}
						>
							{busy ? $_('setup.wizard.continuing') : $_('setup.wizard.begin')}
						</button>
					</div>
				</section>
			{:else if currentStep === 'codex'}
				<section class="setup-wizard__panel">
					<Heading tag="h2" class="text-xl font-semibold">{$_('setup.wizard.codex_title')}</Heading>
					<P class="text-gray-600">{$_('setup.wizard.codex_help')}</P>

					<div class="setup-wizard__codex-list setup-wizard__codex-list--gallery">
						{#each codices as codex (codex.id)}
							{@const branding = defaultCodexBranding(codex.id)}
							<label
								class="setup-wizard__codex-card setup-wizard__codex-card--picker"
								class:setup-wizard__codex-card--selected={selectedCodexId === codex.id}
							>
								<input
									class="setup-wizard__codex-radio"
									type="radio"
									name="codex"
									value={codex.id}
									bind:group={selectedCodexId}
									onchange={() => {
										selectedVersion = latestVersion(codex);
										void applyCodexDefaultBranding(codex.id);
									}}
								/>
								{#if branding}
									<img
										class="setup-wizard__codex-mark-img"
										src={branding.logo}
										alt=""
									/>
								{:else}
									<span class="setup-wizard__codex-mark" aria-hidden="true">
										{(codex.name || codex.id).charAt(0)}
									</span>
								{/if}
								<strong>{codex.name || codex.id}</strong>
							</label>
						{/each}
					</div>

					{#if selectedCodex}
						<div
							class="setup-wizard__codex-detail"
							class:setup-wizard__codex-detail--has-bg={Boolean(selectedCodexBranding)}
							style={selectedCodexBranding
								? `--codex-bg: url(${selectedCodexBranding.background})`
								: ''}
						>
							<div class="setup-wizard__codex-detail-copy">
								<div class="setup-wizard__codex-card-head">
									<h3 class="setup-wizard__codex-detail-title">
										{selectedCodex.name || selectedCodex.id}
									</h3>
									{#if selectedCodex.versions.length > 0}
										<label class="setup-wizard__codex-version">
											<span>{$_('setup.wizard.version')}</span>
											<select
												class="setup-wizard__version-select setup-wizard__version-select--inline"
												bind:value={selectedVersion}
											>
												{#each selectedCodex.versions as version (version)}
													<option value={version}>{version}</option>
												{/each}
											</select>
										</label>
									{/if}
								</div>
								{#if selectedCodexDescription}
									<p class="setup-wizard__codex-description setup-wizard__codex-description--full">
										{selectedCodexDescription}
									</p>
								{/if}
								<a
									href={codexRepositoryHref(selectedCodex)}
									class="setup-wizard__codex-repo"
									target="_blank"
									rel="noopener noreferrer"
								>
									{$_('setup.wizard.official_repository')}
								</a>
							</div>
						</div>
					{/if}
				</section>
			{:else if currentStep === 'token'}
				<section class="setup-wizard__panel">
					<Heading tag="h2" class="text-xl font-semibold">{$_('setup.wizard.token_title')}</Heading>
					<P class="text-gray-600">
						{$_('setup.wizard.token_help')}
					</P>
					<TokenChoiceList
						options={tokenOptions}
						selectedId={tokenChoice}
						monetaryDisabled={$testModeDisableMonetaryTokens}
						locale={primaryLanguage}
						onSelect={selectTokenChoice}
					/>
					{#if tokenChoice === CUSTOM_TOKEN_ID}
						<div class="setup-wizard__field">
							<Label for="token-canister">{$_('setup.wizard.ledger_canister')}</Label>
							<Input
								id="token-canister"
								bind:value={tokenCanisterId}
								placeholder="Ledger canister id"
								oninput={scheduleSymbolLookup}
							/>
						</div>
						<div class="setup-wizard__field">
							<Label for="token-indexer">{$_('setup.wizard.index_canister')}</Label>
							<Input
								id="token-indexer"
								bind:value={tokenIndexerId}
								placeholder="Index canister id"
							/>
						</div>
						<div class="setup-wizard__field">
							<Label>{$_('setup.wizard.token_symbol')}</Label>
							<p class="setup-wizard__symbol" aria-live="polite">
								{#if symbolReading}
									<Spinner size="4" aria-hidden="true" />
									<span class="text-gray-500">Reading from the ledger…</span>
								{:else if tokenSymbol}
									<strong>{tokenSymbol}</strong>
								{:else}
									<span class="text-gray-500">Read from the ledger once you enter its canister id</span>
								{/if}
							</p>
						</div>
					{/if}
				</section>
			{:else if currentStep === 'branding'}
				<section class="setup-wizard__panel setup-wizard__panel--branding">
					<div>
						<Heading tag="h2" class="text-xl font-semibold">{$_('setup.wizard.branding_title')}</Heading>
						<P class="text-gray-600">
							{$_('setup.wizard.branding_help')}
						</P>

						<div class="setup-wizard__field">
							<Label for="welcome-message">{$_('setup.wizard.welcome_message')}</Label>
							<textarea
								id="welcome-message"
								class="setup-wizard__textarea"
								bind:value={welcomeMessage}
								oninput={() => {
									welcomeMessageTouched = true;
									scheduleIdentityDraftSave();
								}}
								onblur={scheduleIdentityDraftSave}
								placeholder={$_('setup.wizard.welcome_placeholder')}
								rows="3"
								maxlength={WELCOME_MESSAGE_MAX + 64}
							></textarea>
							<p
								class="setup-wizard__char-count"
								class:setup-wizard__char-count--over={welcomeMessageOverLimit}
							>
								{welcomeMessage.length} / {WELCOME_MESSAGE_MAX}
							</p>
						</div>
						<div class="setup-wizard__field">
							<Label for="manifesto">{$_('setup.wizard.manifesto')}</Label>
							<textarea
								id="manifesto"
								class="setup-wizard__textarea"
								bind:value={manifesto}
								oninput={() => {
									manifestoTouched = true;
									scheduleIdentityDraftSave();
								}}
								onblur={scheduleIdentityDraftSave}
								placeholder={$_('setup.wizard.manifesto_placeholder')}
								rows="4"
								maxlength={MANIFESTO_MAX + 32}
							></textarea>
							<p
								class="setup-wizard__char-count"
								class:setup-wizard__char-count--over={manifestoOverLimit}
							>
								{manifesto.length} / {MANIFESTO_MAX}
							</p>
						</div>
						<div class="setup-wizard__field">
							<Label for="terms">{$_('setup.wizard.terms')}</Label>
							<textarea
								id="terms"
								class="setup-wizard__textarea"
								bind:value={terms}
								oninput={() => {
									termsTouched = true;
									scheduleIdentityDraftSave();
								}}
								onblur={scheduleIdentityDraftSave}
								placeholder={$_('setup.wizard.terms_placeholder')}
								rows="6"
							></textarea>
							<p
								class="setup-wizard__char-count"
								class:setup-wizard__char-count--over={termsOverLimit}
							>
								{terms.length} / {TERMS_MAX}
							</p>
						</div>
						{#if brandingTextInvalid}
							<p class="setup-wizard__field-error" role="alert">
								{#if welcomeMessageOverLimit}
									{$_('setup.wizard.welcome_over_limit', { values: { max: WELCOME_MESSAGE_MAX } })}
								{:else if manifestoOverLimit}
									{$_('setup.wizard.manifesto_over_limit', { values: { max: MANIFESTO_MAX } })}
								{:else}
									{$_('setup.wizard.terms_over_limit', { values: { max: TERMS_MAX } })}
								{/if}
							</p>
						{/if}

						<div class="setup-wizard__source" role="tablist" aria-label={$_('setup.wizard.branding_source')}>
							<button
								type="button"
								class="setup-wizard__source-btn"
								class:setup-wizard__source-btn--active={brandingSource === 'upload'}
								onclick={() => (brandingSource = 'upload')}
							>
								{$_('setup.wizard.upload')}
							</button>
							<button
								type="button"
								class="setup-wizard__source-btn"
								class:setup-wizard__source-btn--active={brandingSource === 'generate'}
								onclick={() => (brandingSource = 'generate')}
							>
								{$_('setup.wizard.random')}
							</button>
						</div>

						{#if brandingSource === 'generate'}
							<div class="setup-wizard__generate">
								<button
									type="button"
									class="setup-wizard__hero-cta setup-wizard__generate-btn"
									disabled={busy || generatingBranding}
									onclick={generateBrandingFromIdentity}
								>
									{generatingBranding ? $_('setup.wizard.composing') : $_('setup.wizard.random')}
								</button>
								<p class="setup-wizard__generate-hint">
									{$_('setup.wizard.random_hint')}
								</p>
							</div>
						{:else}
							<div class="setup-wizard__uploads">
								<BrandingDropzone label={$_('setup.wizard.logo')} preview={logoPreview} onFile={onLogoFile} />
								<BrandingDropzone
									label={$_('setup.wizard.background')}
									preview={backgroundPreview}
									onFile={onBackgroundFile}
								/>
							</div>
						{/if}

						<div class="setup-wizard__field">
							<Label for="primary-color">{$_('setup.wizard.primary_color')}</Label>
							<Input id="primary-color" type="color" bind:value={primaryColor} class="h-11 w-24 p-1" />
						</div>

					</div>

					<div class="setup-wizard__preview-wrap">
						<p class="setup-wizard__preview-label">{$_('setup.wizard.preview_label')}</p>
						<PublicDashboardPreview
							logoPreview={logoPreview}
							backgroundPreview={backgroundPreview}
							welcomeMessage={welcomeMessage}
							manifesto={manifesto}
							realmName={$realmName || $_('setup.wizard.unnamed_realm')}
							primaryColor={primaryColor}
						/>
					</div>
				</section>
			{:else if currentStep === 'languages'}
				<section class="setup-wizard__panel">
					<Heading tag="h2" class="text-xl font-semibold">{$_('setup.wizard.languages_title')}</Heading>
					<P class="text-gray-600">{$_('setup.wizard.languages_help')}</P>

					<fieldset class="setup-wizard__field">
						<legend class="text-sm font-medium text-gray-700 dark:text-gray-300">
							{$_('setup.wizard.enabled_languages')}
						</legend>
						<div class="setup-wizard__codex-list">
							{#each LOCALE_CATALOG as loc (loc.id)}
								<label
									class="setup-wizard__codex-card setup-wizard__codex-card--compact"
									class:setup-wizard__codex-card--selected={selectedLanguages.includes(loc.id)}
								>
									<input
										type="checkbox"
										checked={selectedLanguages.includes(loc.id)}
										onchange={() => toggleLanguage(loc.id)}
									/>
									<div class="setup-wizard__codex-card-body">
										<strong>{loc.name}</strong>
										<p class="setup-wizard__codex-description text-sm text-gray-600">{loc.id}</p>
									</div>
								</label>
							{/each}
						</div>
					</fieldset>

					<div class="setup-wizard__field">
						<Label for="primary-language">{$_('setup.wizard.primary_language')}</Label>
						<select
							id="primary-language"
							class="setup-wizard__version-select"
							bind:value={primaryLanguage}
						>
							{#each selectedLanguages as loc (loc)}
								<option value={loc}>{localeLabel(loc)}</option>
							{/each}
						</select>
					</div>
					{#if !languagesDraftValid}
						<p class="setup-wizard__field-error" role="alert">
							{$_('setup.wizard.primary_must_be_enabled')}
						</p>
					{/if}
				</section>
			{:else}
				<section class="setup-wizard__panel setup-wizard__panel--review">
					<div>
						<Heading tag="h2" class="text-xl font-semibold">{$_('setup.wizard.review_title')}</Heading>
						<P class="text-gray-600">
							{$_('setup.wizard.review_help')}
						</P>

						<ul class="setup-wizard__review-list">
							<li>
								<span>{$_('setup.wizard.review_codex')}</span>
								<strong>{summaryCodexName || $_('setup.wizard.review_not_chosen')}</strong>
								{#if summaryCodexVersion}
									<em>{summaryCodexVersion}</em>
								{/if}
							</li>
							<li>
								<span>{$_('setup.wizard.review_token')}</span>
								<strong>{summaryTokenSymbol || $_('setup.wizard.review_skipped')}</strong>
							</li>
							<li>
								<span>{$_('setup.wizard.review_languages')}</span>
								<strong>
									{summaryLanguages.map((id) => localeLabel(id)).join(', ') || localeLabel('en')}
								</strong>
								<em>{$_('setup.wizard.review_primary')}: {localeLabel(summaryPrimaryLanguage)}</em>
							</li>
							<li>
								<label for="voting-window-days">
									{$_('setup.wizard.review_voting_window', { default: 'Voting window (days)' })}
								</label>
								<strong>
									<input
										id="voting-window-days"
										class="setup-wizard__review-input"
										type="number"
										min="0"
										step="any"
										bind:value={votingWindowDays}
										oninput={() => (windowTouched = true)}
										disabled={!!launchState && !launchIdle}
									/>
								</strong>
								<em>
									{#if codexRules?.windowDays != null && !windowTouched}
										{$_('setup.wizard.review_voting_window_from_codex', {
											default: 'Set by the codex.'
										})}
									{:else if codexRules === null && !windowTouched}
										{$_('setup.wizard.review_voting_window_unread', {
											default: "The codex's window applies unless you change this."
										})}
									{/if}
									{$_('setup.wizard.review_voting_window_help', {
										default: '0: a vote stays open until its outcome is certain'
									})}
								</em>
							</li>
							<li>
								{#if founderQuorum !== null}
									<label for="quorum-percent">
										{$_('setup.wizard.review_quorum', { default: 'Quorum (%)' })}
									</label>
									<strong>
										<input
											id="quorum-percent"
											class="setup-wizard__review-input"
											type="number"
											min="0"
											max="100"
											step="any"
											bind:value={quorumPercent}
											disabled={!!launchState && !launchIdle}
										/>
									</strong>
									<em data-testid="review-quorum-founder">
										{#if codexRules?.quorumPercent != null}
											{$_('setup.wizard.review_quorum_founder_over_codex', {
												default: 'You set {founder} % earlier. It stands over the {codex} % the codex declares.',
												values: { founder: founderQuorum, codex: codexRules.quorumPercent }
											})}
										{:else}
											{$_('setup.wizard.review_quorum_founder', { default: 'You set this earlier.' })}
										{/if}
									</em>
								{:else if codexRules === undefined}
									<span>{$_('setup.wizard.review_quorum', { default: 'Quorum (%)' })}</span>
									<strong><Spinner size="4" /></strong>
								{:else if codexRules === null}
									<span>{$_('setup.wizard.review_quorum', { default: 'Quorum (%)' })}</span>
									<strong data-testid="review-quorum-unread">
										{$_('setup.wizard.review_quorum_unread', {
											default: "The codex's voting rules could not be read"
										})}
									</strong>
									<em>
										{$_('setup.wizard.review_quorum_unread_help', {
											default:
												'Nothing is asked here: the realm applies the rules the codex declares, and does not launch until its quorum is decided.'
										})}
										<button
											type="button"
											class="setup-wizard__inline-link"
											onclick={() => (codexRulesAttempt += 1)}
										>
											{$_('setup.wizard.try_again', { default: 'Try again' })}
										</button>
									</em>
								{:else if codexRules.quorumPercent !== null}
									<span>{$_('setup.wizard.review_quorum', { default: 'Quorum (%)' })}</span>
									<strong data-testid="review-quorum">{codexRules.quorumPercent}</strong>
									<em>
										{$_('setup.wizard.review_quorum_from_codex', {
											default:
												'Set by the codex: the share of all members who must vote for a realm-wide proposal to count'
										})}
									</em>
								{:else}
									<label for="quorum-percent">
										{$_('setup.wizard.review_quorum', { default: 'Quorum (%)' })}
									</label>
									<strong>
										<input
											id="quorum-percent"
											class="setup-wizard__review-input"
											type="number"
											min="0"
											max="100"
											step="any"
											bind:value={quorumPercent}
											disabled={!!launchState && !launchIdle}
										/>
									</strong>
									<em>
										{$_('setup.wizard.review_quorum_help', {
											default:
												'The share of all members who must vote for a realm-wide proposal to count; with fewer votes it is rejected. 0 means a proposal passes on any number of votes.'
										})}
									</em>
								{/if}
							</li>
							{#if rootPolicy}
								<RootPolicyRow
									root={rootPolicy}
									bind:choice={rootChoice}
									thresholdPercent={rootVoteThreshold(
										rootPolicy,
										founderRules(setupState?.voting_rules),
										codexRules
									)}
									quorumPercent={rootVoteQuorum}
									disabled={!!launchState && !launchIdle}
									founder={setupState?.creator ?? ''}
									bind:emptyRoot
									onpick={() => (rootChoiceTouched = true)}
								/>
							{/if}
							<li>
								<span>{$_('setup.wizard.review_color')}</span>
								<strong class="setup-wizard__review-color">
									<i style={`background:${primaryColor || '#0b1120'}`}></i>
									{hasBrandingDraft || primaryColor ? primaryColor : $_('setup.wizard.review_default')}
								</strong>
							</li>
						</ul>

						{#if launchState && !launchIdle}
						<ol class="setup-wizard__launch-steps" aria-label={$_('setup.wizard.launch_progress')}>
							{#each LAUNCH_PHASES as phase (phase.name)}
								{@const status = launchStepStatus(phase.name)}
								{@const stepError = launchStepError(phase.name)}
								<li
									class="setup-wizard__launch-step"
									class:setup-wizard__launch-step--pending={status === 'pending'}
									class:setup-wizard__launch-step--running={status === 'running'}
									class:setup-wizard__launch-step--completed={status === 'completed'}
									class:setup-wizard__launch-step--failed={status === 'failed'}
								>
									<span class="setup-wizard__launch-step-label">{phase.label}</span>
									<span class="setup-wizard__launch-step-status">
										{#if status === 'running'}
											{$_('setup.wizard.launch_running')}
										{:else if status === 'completed'}
											{$_('setup.wizard.launch_done')}
										{:else if status === 'failed'}
											{$_('setup.wizard.launch_failed')}
										{:else}
											{$_('setup.wizard.launch_pending')}
										{/if}
									</span>
									{#if status === 'failed' && stepError}
										<p class="setup-wizard__launch-step-error" role="alert">{founderLaunchError(stepError)}</p>
									{/if}
								</li>
							{/each}
						</ol>
					{/if}
					</div>

					<div class="setup-wizard__preview-wrap">
						<p class="setup-wizard__preview-label">{$_('setup.wizard.how_it_will_look')}</p>
						<PublicDashboardPreview
							logoPreview={logoPreview}
							backgroundPreview={backgroundPreview}
							welcomeMessage={welcomeMessage}
							manifesto={manifesto}
							realmName={$realmName || $_('setup.wizard.unnamed_realm')}
							primaryColor={primaryColor}
						/>
					</div>
				</section>
			{/if}
			{/key}
		{/if}
	</div>
	{/if}
</div>

<style>
	.setup-wizard {
		min-height: 100vh;
		min-height: 100dvh;
		background: #f8fafc;
		padding: 1.5rem;
	}

	@media (max-width: 639px) {
		.setup-wizard {
			padding: 0.75rem;
		}
	}

	:global(.dark) .setup-wizard {
		background: #0f172a;
	}

	.setup-wizard--welcome {
		display: flex;
		align-items: center;
		justify-content: center;
		padding: 2rem 1.25rem;
		position: relative;
		overflow: hidden;
		background: #ffffff;
	}

	:global(.dark) .setup-wizard--welcome {
		background: #080d1a;
	}

	.setup-wizard__ambient {
		position: absolute;
		inset: 0;
		overflow: hidden;
		pointer-events: none;
	}

	.setup-wizard__ambient-glow {
		position: absolute;
		top: -12%;
		left: 50%;
		width: min(52rem, 125vw);
		height: min(52rem, 125vw);
		transform: translateX(-50%);
		border-radius: 50%;
		background: radial-gradient(
			circle,
			rgba(99, 102, 241, 0.13) 0%,
			rgba(56, 189, 248, 0.07) 38%,
			transparent 68%
		);
	}

	/* Oversized and inset so the rotation never exposes an edge. */
	.setup-wizard__ambient-grid {
		position: absolute;
		inset: -45%;
		background-image:
			linear-gradient(to right, rgba(15, 23, 42, 0.05) 1px, transparent 1px),
			linear-gradient(to bottom, rgba(15, 23, 42, 0.05) 1px, transparent 1px);
		background-size: 72px 72px;
		animation: setup-ambient-drift 36s linear infinite;
		-webkit-mask-image: radial-gradient(ellipse at 50% 45%, #000 0%, transparent 70%);
		mask-image: radial-gradient(ellipse at 50% 45%, #000 0%, transparent 70%);
	}

	:global(.dark) .setup-wizard__ambient-grid {
		background-image:
			linear-gradient(to right, rgba(148, 163, 184, 0.07) 1px, transparent 1px),
			linear-gradient(to bottom, rgba(148, 163, 184, 0.07) 1px, transparent 1px);
	}

	.setup-wizard__ambient-rings {
		position: absolute;
		top: 50%;
		left: 50%;
		width: min(46rem, 118vw);
		height: min(46rem, 118vw);
		transform: translate(-50%, -50%);
	}

	.setup-wizard__ambient-rings polygon,
	.setup-wizard__ambient-rings circle,
	.setup-wizard__ambient-rings rect,
	.setup-wizard__ambient-rings line {
		fill: none;
		stroke: rgba(15, 23, 42, 0.055);
		stroke-width: 1;
	}

	:global(.dark) .setup-wizard__ambient-rings polygon,
	:global(.dark) .setup-wizard__ambient-rings circle,
	:global(.dark) .setup-wizard__ambient-rings rect,
	:global(.dark) .setup-wizard__ambient-rings line {
		stroke: rgba(148, 163, 184, 0.08);
	}

	.setup-wizard__ambient-spin {
		transform-origin: 300px 300px;
		animation: setup-ambient-rotate 80s linear infinite;
	}

	.setup-wizard__ambient-spin--reverse {
		animation-duration: 110s;
		animation-direction: reverse;
	}

	.setup-wizard__ambient-spin--slow {
		animation-duration: 130s;
	}

	.setup-wizard__ambient-spin--slow-reverse {
		animation-duration: 150s;
		animation-direction: reverse;
	}

	/* One full cell, so the loop has no visible seam. */
	@keyframes setup-ambient-drift {
		from {
			transform: rotate(-12deg) translate3d(0, 0, 0);
		}
		to {
			transform: rotate(-12deg) translate3d(72px, 72px, 0);
		}
	}

	@keyframes setup-ambient-rotate {
		from {
			transform: rotate(0deg);
		}
		to {
			transform: rotate(360deg);
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.setup-wizard__ambient-grid,
		.setup-wizard__ambient-spin {
			animation: none;
		}
	}

	.setup-wizard__shell {
		max-width: 1100px;
		margin: 0 auto;
		background: white;
		border: 1px solid #e5e7eb;
		border-radius: 1rem;
		padding: 1.5rem;
		box-shadow: 0 8px 24px rgba(15, 23, 42, 0.06);
		min-width: 0;
	}

	@media (max-width: 639px) {
		.setup-wizard__shell {
			padding: 1rem 0.85rem;
		}
	}

	:global(.dark) .setup-wizard__shell {
		background: #1e293b;
		border-color: #334155;
		box-shadow: 0 8px 24px rgba(0, 0, 0, 0.25);
	}

	.setup-wizard__shell--welcome {
		width: 100%;
		max-width: 42rem;
		border: none;
		box-shadow: none;
		background: transparent;
		padding: 0;
		position: relative;
		z-index: 1;
	}

	:global(.dark) .setup-wizard__shell--welcome {
		background: transparent;
		border: none;
		box-shadow: none;
	}

	.setup-wizard__header {
		display: flex;
		gap: 1rem;
		align-items: center;
		margin-bottom: 1.5rem;
	}

	.setup-wizard__mark {
		width: 2.75rem;
		height: 2.75rem;
	}

	.setup-wizard__eyebrow {
		font-size: 0.875rem;
		color: #64748b;
		margin-bottom: 0.25rem;
	}

	:global(.dark) .setup-wizard__eyebrow {
		color: #94a3b8;
	}

	:global(.setup-wizard__title) {
		font-size: 1.5rem;
		font-weight: 600;
	}

	.setup-wizard__steps {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-start;
		width: 100%;
		min-width: 0;
		row-gap: 0.75rem;
		margin-bottom: 1.75rem;
	}

	.setup-wizard__step-unit {
		display: flex;
		align-items: flex-start;
		flex: 1 1 30%;
		min-width: 30%;
		max-width: 33.333%;
	}

	.setup-wizard__step-rail {
		flex: 0 0 0.55rem;
		align-self: flex-start;
		height: 1px;
		min-width: 0.4rem;
		margin-top: 0.72rem;
		background: #e2e8f0;
	}

	.setup-wizard__step-rail--done {
		background: #0b1120;
	}

	:global(.dark) .setup-wizard__step-rail {
		background: #334155;
	}

	:global(.dark) .setup-wizard__step-rail--done {
		background: #e2e8f0;
	}

	.setup-wizard__step {
		display: flex;
		flex: 1 1 auto;
		flex-direction: column;
		align-items: center;
		gap: 0.3rem;
		min-width: 0;
		width: 100%;
		border: none;
		background: transparent;
		color: #94a3b8;
		padding: 0;
		font-size: 0.6875rem;
		line-height: 1.2;
		text-align: center;
		cursor: pointer;
	}

	.setup-wizard__step-label {
		display: block;
		width: 100%;
		white-space: nowrap;
	}

	.setup-wizard__step--done {
		color: #0b1120;
	}

	.setup-wizard__step--active {
		color: #0b1120;
		font-weight: 600;
	}

	.setup-wizard__step--pending {
		color: #94a3b8;
	}

	:global(.dark) .setup-wizard__step--done,
	:global(.dark) .setup-wizard__step--active {
		color: #f8fafc;
	}

	@media (max-width: 639px) {
		.setup-wizard__step-unit:nth-child(3n + 1) .setup-wizard__step-rail {
			display: none;
		}
	}

	@media (min-width: 640px) {
		.setup-wizard__step-unit {
			flex: 1 1 0;
			min-width: 0;
			max-width: none;
		}

		.setup-wizard__step {
			font-size: 0.75rem;
		}

		.setup-wizard__step-rail {
			flex: 1 1 0.75rem;
			min-width: 0.55rem;
		}
	}

	.setup-wizard__step-index {
		display: inline-flex;
		width: 1.5rem;
		height: 1.5rem;
		align-items: center;
		justify-content: center;
		border-radius: 999px;
		border: 1px solid #cbd5e1;
		background: #ffffff;
		font-size: 0.6875rem;
		flex-shrink: 0;
	}

	.setup-wizard__step-index svg {
		width: 0.8rem;
		height: 0.8rem;
	}

	.setup-wizard__step--done .setup-wizard__step-index {
		background: #0b1120;
		border-color: #0b1120;
		color: #ffffff;
	}

	.setup-wizard__step--active .setup-wizard__step-index {
		background: #ffffff;
		border-color: #0b1120;
		border-width: 2px;
		color: #0b1120;
	}

	:global(.dark) .setup-wizard__step-index {
		background: #0f172a;
		border-color: #475569;
		color: #94a3b8;
	}

	:global(.dark) .setup-wizard__step--done .setup-wizard__step-index {
		background: #e2e8f0;
		border-color: #e2e8f0;
		color: #0b1120;
	}

	:global(.dark) .setup-wizard__step--active .setup-wizard__step-index {
		background: #0f172a;
		border-color: #f8fafc;
		color: #f8fafc;
	}

	.setup-wizard__source {
		display: inline-flex;
		border: 1px solid #e2e8f0;
		border-radius: 999px;
		padding: 0.2rem;
		margin: 0.25rem 0 0.5rem;
	}

	.setup-wizard__source-btn {
		border: none;
		background: transparent;
		color: #64748b;
		border-radius: 999px;
		padding: 0.4rem 1rem;
		font: inherit;
		font-size: 0.875rem;
		cursor: pointer;
	}

	.setup-wizard__source-btn--active {
		background: #0b1120;
		color: #ffffff;
	}

	.setup-wizard__uploads {
		display: grid;
		gap: 0.85rem;
	}

	.setup-wizard__generate {
		display: flex;
		flex-direction: column;
		gap: 0.5rem;
		margin: 0.5rem 0 0.25rem;
	}

	.setup-wizard__generate-btn {
		align-self: flex-start;
		padding: 0.7rem 1.4rem;
	}

	.setup-wizard__generate-hint {
		margin: 0;
		font-size: 0.8125rem;
		color: #64748b;
	}

	.setup-wizard__panel {
		display: flex;
		flex-direction: column;
		gap: 1rem;
	}

	.setup-wizard__panel--branding,
	.setup-wizard__panel--review {
		display: grid;
		grid-template-columns: 1fr;
		gap: 1.5rem;
	}

	@media (min-width: 900px) {
		.setup-wizard__panel--branding,
		.setup-wizard__panel--review {
			grid-template-columns: 1.1fr 0.9fr;
		}
	}

	.setup-wizard__review-list {
		list-style: none;
		margin: 0.5rem 0 0;
		padding: 0;
		display: grid;
		gap: 0.75rem;
	}

	.setup-wizard__review-input {
		width: 6rem;
		padding: 0.25rem 0.5rem;
		border: 1px solid #d1d5db;
		border-radius: 0.375rem;
	}

	.setup-wizard__review-list li {
		display: grid;
		gap: 0.15rem;
		padding: 0.85rem 1rem;
		border: 1px solid #e2e8f0;
		border-radius: 0.75rem;
		background: #f8fafc;
	}

	.setup-wizard__review-list span {
		font-size: 0.75rem;
		letter-spacing: 0.04em;
		text-transform: uppercase;
		color: #64748b;
	}

	.setup-wizard__review-list strong {
		font-size: 1.05rem;
		color: #0b1120;
	}

	.setup-wizard__review-list em {
		font-style: normal;
		font-size: 0.8125rem;
		color: #64748b;
	}

	.setup-wizard__error,
	.setup-wizard__launch-step {
		overflow-wrap: anywhere;
	}

	.setup-wizard__inline-link {
		padding: 0;
		margin-left: 0.25rem;
		border: 0;
		background: none;
		color: inherit;
		font: inherit;
		text-decoration: underline;
		cursor: pointer;
	}

	.setup-wizard__review-color {
		display: inline-flex;
		align-items: center;
		gap: 0.5rem;
	}

	.setup-wizard__review-color i {
		width: 1rem;
		height: 1rem;
		border-radius: 999px;
		border: 1px solid rgba(15, 23, 42, 0.12);
	}

	.setup-wizard__codex-list {
		display: grid;
		gap: 0.75rem;
	}

	.setup-wizard__codex-list--gallery {
		gap: 1rem;
	}

	@media (min-width: 900px) {
		.setup-wizard__codex-list--gallery {
			grid-template-columns: repeat(3, minmax(0, 1fr));
		}
	}

	.setup-wizard__codex-card {
		display: flex;
		flex-direction: column;
		gap: 0.85rem;
		align-items: stretch;
		border: 1px solid #e2e8f0;
		border-radius: 1rem;
		padding: 1.15rem 1.2rem 1.1rem;
		cursor: pointer;
		min-height: 16rem;
		background: #ffffff;
		position: relative;
		transition:
			border-color 0.15s ease,
			box-shadow 0.15s ease,
			background-color 0.15s ease;
	}

	.setup-wizard__codex-card:hover {
		border-color: #94a3b8;
	}

	.setup-wizard__codex-card:has(.setup-wizard__codex-radio:focus-visible) {
		outline: 2px solid #2563eb;
		outline-offset: 2px;
	}

	.setup-wizard__codex-card--selected {
		border-color: #0b1120;
		background: #f8fafc;
		box-shadow: 0 14px 36px rgba(15, 23, 42, 0.06);
	}

	.setup-wizard__codex-card--compact {
		min-height: 0;
		flex-direction: row;
		align-items: flex-start;
		padding: 0.85rem 1rem;
		border-radius: 0.75rem;
	}

	.setup-wizard__codex-card--picker {
		min-height: 0;
		align-items: center;
		justify-content: center;
		text-align: center;
		padding: 1.1rem 0.85rem 1rem;
		gap: 0.7rem;
	}

	.setup-wizard__codex-card--picker strong {
		font-size: 1rem;
		letter-spacing: -0.02em;
	}

	.setup-wizard__codex-radio {
		position: absolute;
		opacity: 0;
		pointer-events: none;
	}

	.setup-wizard__codex-mark {
		display: inline-flex;
		width: 2.5rem;
		height: 2.5rem;
		align-items: center;
		justify-content: center;
		border: 1px solid #0b1120;
		border-radius: 999px;
		font-family: Fraunces, Georgia, 'Times New Roman', serif;
		font-size: 1.2rem;
		color: #0b1120;
		flex-shrink: 0;
	}

	.setup-wizard__codex-card--selected .setup-wizard__codex-mark {
		background: #0b1120;
		color: #ffffff;
	}

	.setup-wizard__codex-mark-img {
		width: 2.75rem;
		height: 2.75rem;
		object-fit: contain;
		border-radius: 0.45rem;
	}

	.setup-wizard__codex-card-body {
		display: flex;
		flex-direction: column;
		gap: 0.55rem;
		flex: 1;
		min-width: 0;
	}

	.setup-wizard__codex-card-head {
		display: flex;
		align-items: flex-start;
		justify-content: space-between;
		gap: 0.75rem;
	}

	.setup-wizard__codex-foot {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 0.75rem;
		margin-top: auto;
	}

	.setup-wizard__codex-version {
		display: inline-flex;
		align-items: center;
		gap: 0.4rem;
		font-size: 0.75rem;
		color: #64748b;
		flex-shrink: 0;
	}

	.setup-wizard__version-select--inline {
		width: auto;
		min-width: 6.5rem;
		padding: 0.35rem 0.5rem;
		font-size: 0.8125rem;
	}

	.setup-wizard__codex-description {
		display: -webkit-box;
		-webkit-box-orient: vertical;
		-webkit-line-clamp: 4;
		overflow: hidden;
		margin: 0;
		font-size: 0.9rem;
		line-height: 1.6;
		color: #475569;
	}

	.setup-wizard__codex-description--expanded,
	.setup-wizard__codex-description--full {
		display: block;
		-webkit-line-clamp: unset;
		overflow: visible;
	}

	.setup-wizard__codex-detail {
		position: relative;
		isolation: isolate;
		overflow: hidden;
		border: 1px solid #e2e8f0;
		border-radius: 1rem;
		padding: 1.35rem 1.4rem 1.4rem;
		background: #f8fafc;
	}

	.setup-wizard__codex-detail--has-bg {
		background-image: var(--codex-bg);
		background-size: cover;
		background-position: center;
		border-color: transparent;
	}

	.setup-wizard__codex-detail--has-bg::before {
		content: '';
		position: absolute;
		inset: 0;
		background: rgba(15, 23, 42, 0.7);
		z-index: 0;
	}

	.setup-wizard__codex-detail-copy {
		position: relative;
		z-index: 1;
		display: flex;
		flex-direction: column;
		gap: 0.75rem;
		min-width: 0;
	}

	.setup-wizard__codex-detail-title {
		margin: 0;
		font-size: 1.35rem;
		font-weight: 650;
		letter-spacing: -0.02em;
		color: #0b1120;
	}

	.setup-wizard__codex-detail--has-bg .setup-wizard__codex-detail-title,
	.setup-wizard__codex-detail--has-bg .setup-wizard__codex-version,
	.setup-wizard__codex-detail--has-bg .setup-wizard__codex-description {
		color: #f8fafc;
	}

	.setup-wizard__codex-detail--has-bg .setup-wizard__version-select--inline {
		color: #f8fafc;
		background: rgba(15, 23, 42, 0.35);
		border-color: rgba(248, 250, 252, 0.35);
	}

	.setup-wizard__codex-repo {
		font-size: 0.8125rem;
		color: #64748b;
		text-decoration: none;
	}

	.setup-wizard__codex-repo:hover {
		color: #0b1120;
		text-decoration: underline;
	}

	.setup-wizard__codex-detail--has-bg .setup-wizard__codex-repo {
		color: #e2e8f0;
	}

	.setup-wizard__codex-detail--has-bg .setup-wizard__codex-repo:hover {
		color: #ffffff;
	}

	.setup-wizard__panel--welcome {
		align-items: center;
		text-align: center;
		padding: 0;
		max-width: none;
	}

	.setup-wizard__hero {
		gap: 0;
	}

	.setup-wizard__hero-title {
		font-family: Fraunces, Georgia, 'Times New Roman', serif;
		font-size: clamp(2.75rem, 8vw, 5rem);
		font-weight: 400;
		line-height: 1.05;
		letter-spacing: -0.03em;
		color: #0b1120;
		margin: 0 0 1.5rem;
		animation: setup-welcome-fade-in 0.6s ease-out 0.08s both;
	}

	:global(.dark) .setup-wizard__hero-title {
		color: #f8fafc;
	}

	.setup-wizard__hero-lead {
		color: #5b6478;
		font-size: clamp(1rem, 2.4vw, 1.1875rem);
		font-weight: 300;
		line-height: 1.75;
		max-width: 35rem;
		margin: 0 auto;
		animation: setup-welcome-fade-in 0.6s ease-out 0.16s both;
	}

	.setup-wizard__hero-cta {
		display: inline-block;
		padding: 1rem 3.5rem;
		border-radius: 999px;
		border: 1.5px solid #0b1120;
		background: transparent;
		color: #0b1120;
		font-family: inherit;
		font-size: 1rem;
		font-weight: 500;
		cursor: pointer;
		transition:
			background-color 0.2s ease,
			color 0.2s ease;
	}

	.setup-wizard__hero-cta:hover:not(:disabled) {
		background: #0b1120;
		color: #ffffff;
	}

	.setup-wizard__hero-cta:disabled {
		opacity: 0.55;
		cursor: not-allowed;
	}

	:global(.dark) .setup-wizard__hero-cta {
		border-color: #e2e8f0;
		color: #e2e8f0;
	}

	:global(.dark) .setup-wizard__hero-cta:hover:not(:disabled) {
		background: #e2e8f0;
		color: #0b1120;
	}

	:global(.dark) .setup-wizard__hero-lead {
		color: #94a3b8;
	}

	/* Outranks the later, equally specific .setup-wizard__actions margin. */
	.setup-wizard__hero .setup-wizard__actions--welcome {
		margin-top: 3.25rem;
		justify-content: center;
		animation: setup-welcome-rise 0.55s ease-out 0.24s both;
	}

	@keyframes setup-welcome-fade-in {
		from {
			opacity: 0;
		}
		to {
			opacity: 1;
		}
	}

	@keyframes setup-welcome-rise {
		from {
			opacity: 0;
			transform: translateY(0.5rem);
		}
		to {
			opacity: 1;
			transform: translateY(0);
		}
	}

	.setup-wizard__field {
		display: flex;
		flex-direction: column;
		gap: 0.35rem;
	}

	.setup-wizard__symbol {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		min-height: 1.5rem;
		font-size: 0.875rem;
	}

	.setup-wizard__version-select {
		display: block;
		width: 100%;
		border: 1px solid #d1d5db;
		border-radius: 0.5rem;
		background: #f9fafb;
		color: #111827;
		font-size: 0.875rem;
		padding: 0.625rem 0.75rem;
	}

	:global(.dark) .setup-wizard__version-select {
		border-color: #475569;
		background: #0f172a;
		color: #f1f5f9;
	}

	.setup-wizard__actions {
		display: flex;
		flex-wrap: wrap;
		gap: 0.75rem;
		margin-top: 0.5rem;
	}

	.setup-wizard__actions--toolbar {
		margin-top: 0;
		margin-bottom: 1.5rem;
	}

	.setup-wizard__loading {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: 0.75rem;
		padding: 2rem 0;
		color: #5b6478;
		font-weight: 300;
	}

	:global(.dark) .setup-wizard__loading {
		color: #94a3b8;
	}

	.setup-wizard__error {
		background: #fef2f2;
		border: 1px solid #fecaca;
		color: #b91c1c;
		border-radius: 0.5rem;
		padding: 0.75rem 1rem;
		margin-bottom: 1rem;
	}

	:global(.dark) .setup-wizard__error {
		background: #450a0a;
		border-color: #7f1d1d;
		color: #fca5a5;
	}

	.setup-wizard__summary {
		display: grid;
		gap: 0.75rem;
	}

	.setup-wizard__launch-steps {
		display: grid;
		gap: 0.5rem;
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.setup-wizard__launch-step {
		display: grid;
		grid-template-columns: 1fr auto;
		gap: 0.25rem 1rem;
		border: 1px solid #e2e8f0;
		border-radius: 0.5rem;
		padding: 0.75rem 1rem;
	}

	.setup-wizard__launch-step--running {
		border-color: #93c5fd;
		background: #eff6ff;
	}

	.setup-wizard__launch-step--completed {
		border-color: #86efac;
		background: #f0fdf4;
	}

	.setup-wizard__launch-step--failed {
		border-color: #fca5a5;
		background: #fef2f2;
	}

	.setup-wizard__launch-step-label {
		font-weight: 500;
		color: #0f172a;
	}

	.setup-wizard__launch-step-status {
		font-size: 0.875rem;
		color: #64748b;
	}

	.setup-wizard__launch-step-error {
		grid-column: 1 / -1;
		margin: 0;
		font-size: 0.875rem;
		color: #b91c1c;
	}

	.setup-wizard__textarea {
		display: block;
		width: 100%;
		border: 1px solid #d1d5db;
		border-radius: 0.5rem;
		background: #f9fafb;
		color: #111827;
		font-size: 0.875rem;
		line-height: 1.5;
		padding: 0.625rem 0.75rem;
		resize: vertical;
		min-height: 5rem;
	}

	:global(.dark) .setup-wizard__textarea {
		border-color: #475569;
		background: #0f172a;
		color: #f1f5f9;
	}

	.setup-wizard__char-count {
		font-size: 0.75rem;
		color: #64748b;
		text-align: right;
		margin: 0;
	}

	.setup-wizard__char-count--over {
		color: #b91c1c;
		font-weight: 600;
	}

	.setup-wizard__field-error {
		font-size: 0.875rem;
		color: #b91c1c;
		margin: 0;
	}

	.setup-wizard__preview-wrap {
		display: flex;
		flex-direction: column;
		gap: 0.5rem;
		min-height: 360px;
	}

	.setup-wizard__preview-label {
		font-size: 0.75rem;
		font-weight: 600;
		text-transform: uppercase;
		letter-spacing: 0.04em;
		color: #64748b;
		margin: 0;
	}
</style>
