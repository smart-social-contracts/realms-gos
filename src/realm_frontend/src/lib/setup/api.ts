import { backendActorReady } from '$lib/canisters';
import { read, run, must, type Reply } from '$lib/realm';
import {
	getExtensionManifest,
	getFileRegistryCanisterIds,
	getReleaseListText,
	latestVersions,
	listRegistryCodices
} from '$lib/file-registry-client';
import coreExtensions from '../../../../../core-extensions.json';
import { lookupLedgerDecimals, lookupLedgerSymbol } from './ledgerSymbol';
import { catalogTokenOptions, configureTokenPayload, type SharedTokenOption } from './sharedTokens';
import { LAUNCH_PHASES, declaredVoting, type DeclaredVoting } from './wizardLogic';
import { bareVersion, listedForInstall, readLock, type ReleaseList } from './releaseList';
import type {
	AvailableCodex,
	SetupActionResult,
	SetupDraft,
	SetupDraftPartial,
	SetupDraftSaveResult,
	SetupLanguages,
	SetupLaunchResult,
	SetupLaunchState,
	SetupState
} from './types';

const CODEX_INSTALL_POLL_MS = 5_000;
const CODEX_INSTALL_TIMEOUT_MS = 40 * 60 * 1_000;
const RAW_INSTALL_CALL_GRACE_MS = 90_000;
const RAW_COMPLETE_CALL_GRACE_MS = 60_000;
const COMPLETE_SETUP_POLL_MS = 5_000;
const COMPLETE_SETUP_TIMEOUT_MS = 5 * 60 * 1_000;
const LAUNCH_STATUS_POLL_MS = 5_000;
const HIDDEN_CODICES = new Set(['common', 'westminster', '_common']);
const DRAFT_KEY = 'realm_setup_draft';
/** Extensions every realm gets, whatever its codex: the repository's core-extensions.json. */
const CORE_EXTENSIONS: readonly string[] = coreExtensions.core_extensions;

// SetupStageGate restores portal auth before the wizard mounts; the store may already hold an
// authenticated actor while backendReady is still waiting on realmInfo.fetch(). Wait for the actor only.
async function setupRead(name: string, args: object = {}): Promise<Reply> {
	await backendActorReady;
	return read(name, args);
}

async function setupRun(name: string, args: object = {}): Promise<Reply> {
	await backendActorReady;
	return run(name, args);
}

function actionResult(reply: Reply, extra: Partial<SetupActionResult> = {}): SetupActionResult {
	return reply.ok ? { success: true, ...extra } : { success: false, error: reply.error };
}

// ── The wizard draft: kept in this browser, applied to the realm at launch ──
//
// The branding images are the exception: the realm takes them when the founder saves them, and this browser keeps them
// only as a cache. Its storage is per origin (the realm's own, or the portal's frame, which Chrome partitions) and holds
// about 5 MB, so the launch may run where it has none: the realm still has them.

type StoredDraft = { draft: SetupDraft; assets: { logo?: string; background?: string } };

function draftKey(): string {
	const ids = (globalThis as { __CANISTER_IDS?: { realm_backend?: string } }).__CANISTER_IDS;
	return `${DRAFT_KEY}:${ids?.realm_backend ?? ''}`;
}

function loadDraft(): StoredDraft {
	try {
		return JSON.parse(localStorage.getItem(draftKey()) || 'null') ?? { draft: {}, assets: {} };
	} catch {
		return { draft: {}, assets: {} };
	}
}

/** Give the realm the images this browser does not know it has yet; a refusal (setup.IMAGE_MAX) comes back as is. */
async function sendBrandingImages(
	images: { logo?: string; background?: string },
	cached: StoredDraft['assets']
): Promise<Reply | null> {
	const values = {
		logo_url: images.logo !== cached.logo ? images.logo : undefined,
		background_image_url: images.background !== cached.background ? images.background : undefined
	};
	if (values.logo_url === undefined && values.background_image_url === undefined) return null;
	return setupRun('setup_step', { step: 'branding', ...values });
}

/** Keep the draft in this browser, with the images if they fit (the realm has them either way). Throws when even the
 * draft alone does not fit. */
function storeDraft({ draft, assets }: StoredDraft): void {
	try {
		localStorage.setItem(draftKey(), JSON.stringify({ draft, assets }));
	} catch {
		localStorage.setItem(draftKey(), JSON.stringify({ draft, assets: {} }));
	}
}

export async function saveSetupDraft(partial: SetupDraftPartial): Promise<SetupDraftSaveResult> {
	const { branding, ...rest } = partial;
	const images = { logo: branding?.logo_data_url, background: branding?.background_data_url };
	const sent = await sendBrandingImages(images, loadDraft().assets);
	if (sent && !sent.ok) return { success: false, error: sent.error };
	// Read the draft after the send, which can take seconds: a save made meanwhile is kept, not overwritten.
	const { draft, assets } = loadDraft();
	const next: SetupDraft = { ...draft, ...(rest as SetupDraft) };
	if (branding) {
		const markers = { ...(draft.branding ?? {}) };
		if (images.logo !== undefined) Object.assign(markers, { logo: true, logo_size: images.logo.length });
		if (images.background !== undefined) {
			Object.assign(markers, { background: true, background_size: images.background.length });
		}
		if (branding.colors) markers.colors = branding.colors;
		next.branding = markers;
	}
	if (images.logo !== undefined) assets.logo = images.logo;
	if (images.background !== undefined) assets.background = images.background;
	try {
		storeDraft({ draft: next, assets });
	} catch (err) {
		const reason = err instanceof Error ? err.message : String(err);
		return { success: false, error: `This browser could not keep the setup draft: ${reason}` };
	}
	return { success: true, draft: next };
}

export async function fetchSetupDraftAsset(kind: 'logo' | 'background'): Promise<string | null> {
	return loadDraft().assets[kind] ?? null;
}

// ── Setup state ──

let launch: SetupLaunchState | null = null;

/** The tokens the realm offers as its treasury token (``token_catalog``). */
export async function fetchTokenCatalog(): Promise<SharedTokenOption[]> {
	return catalogTokenOptions((await must(setupRead('token_catalog'))).tokens);
}

export async function fetchSetupState(): Promise<SetupState> {
	const [state, status, catalog] = await Promise.all([
		setupRun('setup_state'),
		setupRead('codex_status', { count: 1 }),
		setupRead('token_catalog')
	]);
	if (!state.ok) {
		const info = await must(setupRead('realm_info'));
		return {
			status: info.realm.status || 'alpha',
			creator: '',
			is_caller_authorized: false,
			codex: null,
			token: null,
			branding: null
		};
	}
	const realm = state.realm;
	const codex = status.ok && status.codex;
	const branded = realm.logo_url || realm.background_image_url || realm.primary_color;
	return {
		status: state.status,
		creator: state.founder,
		is_caller_authorized: true,
		codex: codex ? { package: codex.id.split('@')[0], version: codex.version } : null,
		token: realm.token_canister_id
			? {
					token_canister_id: realm.token_canister_id,
					symbol: realm.accounting_currency,
					decimals: realm.accounting_currency_decimals
				}
			: null,
		branding: branded
			? {
					logo_data_url: realm.logo_url || undefined,
					background_data_url: realm.background_image_url || undefined,
					colors: { primary: realm.primary_color || undefined }
				}
			: null,
		identity: { manifesto: realm.manifesto, welcome_message: realm.welcome_message },
		realm_name: realm.name,
		realm_manifesto: realm.manifesto,
		realm_welcome_message: realm.welcome_message,
		realm_token_canister_id: realm.token_canister_id || null,
		token_catalog: catalog.ok ? catalogTokenOptions(catalog.tokens) : [],
		voting_rules: (status.ok && status.governance?.rules) || undefined,
		root_policy: state.root_policy || undefined,
		draft: loadDraft().draft,
		launch: launch ?? undefined
	};
}

/** The realm's file registry (this build's when the caller cannot see the realm's), or '' when it has none. */
async function setupRegistry(): Promise<string> {
	const state = await setupRun('setup_state');
	const registry = (state.ok && state.realm.file_registry_canister_id) || getFileRegistryCanisterIds()[0];
	if (!registry && state.ok) throw new Error('This realm has no file registry configured');
	return registry || '';
}

/**
 * The list of the packages of the realm's release that its file registry holds (release/<the version the realm's
 * status says, without its v>/packages.lock.json), with the digests the realm pins (``trusted_approvers``). Null, so
 * that the wizard installs as before and the trust policy decides, only where both reads worked, the realm pins no
 * digest, and the registry holds no list. A realm that pins digests was set up from a list: that list missing is an
 * Error, as is a read that failed, a status without a version, or a list that cannot be read.
 */
export async function realmReleaseList(): Promise<{ list: ReleaseList; pins: string[] } | null> {
	const state = await must(setupRun('setup_state'));
	const status = await must(setupRead('status'));
	if (typeof status.version !== 'string' || !status.version) {
		throw new Error("The realm's status names no version, so the list of its release cannot be found");
	}
	const version = bareVersion(status.version);
	const pins: string[] = Array.isArray(state.realm.trusted_approvers) ? state.realm.trusted_approvers : [];
	const registry = state.realm.file_registry_canister_id || getFileRegistryCanisterIds()[0];
	if (!registry) throw new Error('This realm has no file registry configured');
	const text = await getReleaseListText(registry, version);
	if (text === null) {
		if (pins.some((pin) => typeof pin === 'string' && pin.startsWith('sha256:'))) {
			throw new Error(
				`The list of release ${version}, which this realm was set up from, is not in its file registry`
			);
		}
		return null;
	}
	return { list: readLock(text, version), pins };
}

/**
 * The codices published in the realm's file registry (this build's when the caller cannot see the realm's); where the
 * registry holds the list of the realm's release, only those it lists, at the version it lists: each is asked for by
 * its id and version, and one whose manifest the registry does not hold there is left out. Otherwise every page of
 * the registry's listing of codices (``listRegistryCodices``).
 */
export async function listAvailableCodices(): Promise<AvailableCodex[]> {
	const registry = await setupRegistry();
	if (!registry) return [];
	// A caller who may not configure the realm browses this build's registry and can install nothing: no list applies.
	const release = (await setupRun('setup_state')).ok ? await realmReleaseList() : null;
	const codices = release
		? [...release.list.packages]
				.filter(([id, entry]) => entry.kind === 'codex' && !HIDDEN_CODICES.has(id))
				.map(([id, entry]) => ({ codex_id: id, versions: [entry.version], latest: entry.version, listed: true }))
		: (await listRegistryCodices(registry))
				.filter((c) => !HIDDEN_CODICES.has(c.codex_id))
				.map((c) => ({ ...c, listed: false }));
	const shown = await Promise.all(
		codices.map(async (c): Promise<AvailableCodex | null> => {
			const manifest = c.latest ? await getExtensionManifest(registry, c.codex_id, c.latest) : null;
			if (c.listed && !manifest) return null; // the registry does not hold the version the release lists
			return {
				id: c.codex_id,
				versions: c.versions,
				name: String(manifest?.name || c.codex_id),
				description: String(manifest?.description || ''),
				repository: String(manifest?.repository || '')
			};
		})
	);
	return shown.filter((c): c is AvailableCodex => c !== null);
}

/**
 * The voting rules ``codex`` declares, read from its manifest in the realm's file registry, or null when the manifest
 * could not be read: the wizard then asks nothing and sends nothing over what the codex may declare.
 */
export async function codexVoting(codex: { package: string; version: string }): Promise<DeclaredVoting | null> {
	const registry = await setupRegistry().catch(() => '');
	const manifest = registry ? await getExtensionManifest(registry, codex.package, codex.version) : null;
	return manifest ? declaredVoting(manifest) : null;
}

export function isAmbiguousInstallError(error: unknown): boolean {
	const message = error instanceof Error ? error.message : String(error);
	return /returned undefined|cannot determine if the call was successful/i.test(message);
}

function sleep(ms: number): Promise<void> {
	return new Promise((resolve) => setTimeout(resolve, ms));
}

type RaceOutcome<T> = {
	settled: boolean;
	result?: T;
	error?: unknown;
};

async function raceWithGrace<T>(promise: Promise<T>, graceMs: number): Promise<RaceOutcome<T>> {
	let settled = false;
	let result: T | undefined;
	let error: unknown;

	const settlement = promise.then(
		(value) => {
			settled = true;
			result = value;
		},
		(err) => {
			settled = true;
			error = err;
		}
	);

	await Promise.race([sleep(graceMs), settlement]);
	return { settled, result, error };
}

export async function pollUntilCodexInstalled(
	packageName: string,
	version: string,
	timeoutMs = CODEX_INSTALL_TIMEOUT_MS,
	intervalMs = CODEX_INSTALL_POLL_MS
): Promise<void> {
	const installed = (state: SetupState) =>
		state.codex?.package === packageName && (!version || state.codex?.version === version);
	const deadline = Date.now() + timeoutMs;
	while (Date.now() < deadline) {
		if (installed(await fetchSetupState())) return;
		await sleep(intervalMs);
	}
	if (installed(await fetchSetupState())) return;
	throw new Error(
		`Codex installation timed out after ${Math.round(timeoutMs / 60_000)} minutes. Please refresh and check setup state.`
	);
}

async function pollUntilSetupComplete(
	timeoutMs = COMPLETE_SETUP_TIMEOUT_MS,
	intervalMs = COMPLETE_SETUP_POLL_MS
): Promise<void> {
	const deadline = Date.now() + timeoutMs;
	while (Date.now() < deadline) {
		if ((await fetchSetupState()).status !== 'setup') return;
		await sleep(intervalMs);
	}
	throw new Error(
		`Setup completion timed out after ${Math.round(timeoutMs / 60_000)} minutes. Please refresh and check realm status.`
	);
}

/**
 * Install ``payload.package`` at ``payload.version`` (``codex_install``). The realm does not take
 * codex ``params``. When the call's outcome is lost, poll the setup state instead.
 */
export async function installSetupCodex(
	payload: {
		package: string;
		version: string;
		params?: Record<string, unknown>;
	},
	options?: {
		rawCallGraceMs?: number;
		pollTimeoutMs?: number;
		pollIntervalMs?: number;
	}
): Promise<SetupActionResult> {
	const { settled, result, error } = await raceWithGrace(
		setupRun('codex_install', await codexInstallArgs(payload)),
		options?.rawCallGraceMs ?? RAW_INSTALL_CALL_GRACE_MS
	);
	if (settled && error === undefined) {
		return actionResult(result!, {
			resolved_version: payload.version,
			setup_codex: { package: payload.package, version: payload.version }
		});
	}
	if (settled && !isAmbiguousInstallError(error)) throw error;
	await pollUntilCodexInstalled(
		payload.package,
		payload.version,
		options?.pollTimeoutMs,
		options?.pollIntervalMs
	);
	return { success: true, resolved_version: payload.version };
}

async function tokenStep(payload: Record<string, unknown>) {
	const ledger = String(payload.token_canister_id);
	const symbol = String(payload.symbol || '') || (await lookupLedgerSymbol(ledger).catch(() => ''));
	// The realm counts its currency in its ledger's decimals and refuses any other: the ledger says which.
	const decimals = await lookupLedgerDecimals(ledger).catch(() => payload.decimals);
	return {
		step: 'tokens',
		token_canister_id: ledger,
		accounting_currency: symbol || undefined,
		accounting_currency_decimals: decimals
	};
}

/**
 * Adopt a treasury ledger: ``token_canister_id``, with ``symbol`` (read from the ledger when absent) and the
 * ledger's own decimals (``decimals`` only when the ledger cannot be asked; the realm then checks them).
 */
export async function configureSetupToken(payload: Record<string, unknown>): Promise<SetupActionResult> {
	const step = await tokenStep(payload);
	return actionResult(await setupRun('setup_step', step), {
		token: { token_canister_id: step.token_canister_id, symbol: step.accounting_currency }
	});
}

export async function applySetupDraftToken(): Promise<SetupActionResult> {
	try {
		const payload = configureTokenPayload(loadDraft().draft.token, await fetchTokenCatalog());
		if (!payload) return { success: false, error: 'token_canister_id is required' };
		return await configureSetupToken(payload);
	} catch (err) {
		return {
			success: false,
			error: err instanceof Error ? err.message : 'Could not apply treasury ledger'
		};
	}
}

export async function setSetupBranding(payload: {
	logo_data_url?: string;
	background_data_url?: string;
	colors?: { primary?: string };
	manifesto?: string;
	welcome_message?: string;
}): Promise<SetupActionResult> {
	const branding = await setupRun('setup_step', {
		step: 'branding',
		logo_url: payload.logo_data_url,
		background_image_url: payload.background_data_url,
		primary_color: payload.colors?.primary
	});
	if (!branding.ok) return actionResult(branding);
	return actionResult(
		await setupRun('setup_step', {
			step: 'realm',
			manifesto: payload.manifesto,
			welcome_message: payload.welcome_message
		})
	);
}

// ── Launch: apply the draft, then open the realm ──

function setLaunchStep(name: string, status: 'running' | 'completed' | 'failed', error: string | null = null) {
	launch = {
		...launch!,
		phase: name,
		updated_at: String(Date.now()),
		steps: launch!.steps.map((s) => (s.name === name ? { name, status, error } : s))
	};
}

/**
 * Install the core extensions and the codex's dependencies that the realm does not have yet, each at its newest
 * published version. The portal installs none (codex and extensions are chosen here), and the codex's hooks and the
 * realm's pages expect them, so they go in before the codex while the founder may still install extensions.
 */
async function installRealmExtensions(codex: { package: string; version: string }): Promise<Reply | null> {
	const registry = await setupRegistry();
	if (!registry) return { ok: false, error: 'This realm has no file registry to install extensions from' };
	const manifest = await getExtensionManifest(registry, codex.package, codex.version);
	const dependencies = Array.isArray(manifest?.dependencies) ? (manifest.dependencies as string[]) : [];
	const installed = new Set<string>();
	for (let from: number | null = 1; from !== null; ) {
		const page = await setupRead('extension_list', { from, count: 500 });
		if (!page.ok) return page;
		for (const ext of page.extensions) installed.add(ext.id);
		from = page.next ?? null;
	}
	const release = await realmReleaseList();
	const wanted = new Set([...CORE_EXTENSIONS, ...dependencies].filter((id) => !installed.has(id)));
	// Only these ids: the registry's pages, which sort by id, up to the last of them (latestVersions).
	const latest = release ? new Map<string, string>() : await latestVersions(registry, 'ext', wanted);
	for (const id of new Set([...CORE_EXTENSIONS, ...dependencies])) {
		if (installed.has(id)) continue;
		let args: Record<string, string>;
		if (release) {
			// The release's list: its version, named by its digest, which the realm must pin.
			const entry = listedForInstall(release.list, id, release.pins);
			args = { extension: id, version: entry.version, checksum: entry.digest };
		} else {
			const version = latest.get(id);
			if (!version) return { ok: false, error: `${id} is not published in the realm's file registry` };
			args = { extension: id, version };
		}
		const reply = await setupRun('extension_install', args);
		if (!reply.ok) return { ok: false, error: `${id} ${args.version}: ${reply.error}` };
	}
	return null;
}

/** ``codex_install``'s arguments for ``codex``: named by the digest of the release's list where there is one. */
async function codexInstallArgs(codex: { package: string; version: string }): Promise<Record<string, string>> {
	const release = await realmReleaseList();
	if (!release) return { codex: codex.package, version: codex.version };
	const entry = listedForInstall(release.list, codex.package, release.pins);
	if (entry.kind !== 'codex' || entry.version !== codex.version) {
		throw new Error(`${codex.package} ${codex.version} is not the codex the list of release ${release.list.gosVersion} names`);
	}
	return { codex: codex.package, version: entry.version, checksum: entry.digest };
}

/** The founder's languages as the realm takes them (BCP 47 tags, the first its default), or none if they chose none. */
export function launchLanguages(chosen: SetupLanguages | null | undefined): string[] | undefined {
	const list = (chosen?.languages ?? []).filter((id) => typeof id === 'string' && id.length > 0);
	if (list.length === 0) return undefined;
	const primary = chosen?.primary_language;
	return primary && list.includes(primary) ? [primary, ...list.filter((id) => id !== primary)] : list;
}

/** ``cached`` as ``value`` when the realm holds no ``image`` (``realm_image``: a query, one image a reply), else none. */
async function imageTheRealmLacks(
	image: 'logo_url' | 'background_image_url',
	cached: string | undefined
): Promise<{ ok: true; value?: string } | { ok: false; error: string }> {
	if (cached === undefined) return { ok: true };
	const held = await setupRead('realm_image', { image });
	if (!held.ok) return held;
	return { ok: true, value: held.value ? undefined : cached };
}

async function runLaunch({ draft, assets }: StoredDraft): Promise<void> {
	const codex = draft.codex!;
	const phases: Record<string, () => Promise<Reply | null>> = {
		install_extensions: () => installRealmExtensions(codex),
		install_codex: async () => {
			const status = await setupRead('codex_status', { count: 1 });
			const active = status.ok && status.codex?.id === `${codex.package}@${codex.version}`;
			return active ? null : setupRun('codex_install', await codexInstallArgs(codex));
		},
		configure_token: async () => {
			const payload = configureTokenPayload(draft.token, await fetchTokenCatalog());
			return payload ? setupRun('setup_step', await tokenStep(payload)) : null;
		},
		// The realm's images win: the founder may have replaced one in another browser since this one cached it. A
		// cached image goes only where the realm has none (a draft saved by a release that kept images in the browser
		// until launch); an image left out of the call (JSON drops it) stays as the realm has it.
		upload_branding: async () => {
			const [logo, background] = await Promise.all([
				imageTheRealmLacks('logo_url', assets.logo),
				imageTheRealmLacks('background_image_url', assets.background)
			]);
			if (!logo.ok) return logo;
			if (!background.ok) return background;
			return setupRun('setup_step', {
				step: 'branding',
				logo_url: logo.value,
				background_image_url: background.value,
				primary_color: draft.branding?.colors?.primary
			});
		},
		apply_identity: () =>
			setupRun('setup_step', {
				step: 'realm',
				manifesto: draft.identity?.manifesto,
				welcome_message: draft.identity?.welcome_message,
				languages: launchLanguages(draft.languages)
			}),
		// The voting window new proposals get (seconds; 0: open until the outcome is certain) when the founder changed it or
		// the codex declares none, and the quorum the founder chose when the codex declares none. It comes after
		// install_codex, and sends only those: a rule it leaves out stays the one the codex declares.
		configure_governance: async () => {
			const { voting_window, voting_quorum } = draft.governance ?? {};
			const rules = {
				...(voting_window == null ? {} : { voting_window }),
				...(voting_quorum == null ? {} : { voting_quorum })
			};
			if (Object.keys(rules).length) {
				const set = await setupRun('governance_update', rules);
				if (!set.ok) return set;
			}
			// The root's policy the founder picked, after the voting rules: in setup the root decides it directly.
			const root = draft.root_policy;
			if (!root) return null;
			const state = await setupRun('setup_state');
			const department = (state.ok && state.root_policy?.department) || 'Administration';
			return setupRun('department_set_policy', { department, ...root });
		},
		// A root nobody could act for launches only when the founder said so (setup_launch's empty_root)
		complete: () => setupRun('setup_launch', draft.empty_root ? { empty_root: true } : {})
	};
	for (const { name } of LAUNCH_PHASES) {
		setLaunchStep(name, 'running');
		const reply = await phases[name]().catch((e: unknown) => ({
			ok: false as const,
			error: e instanceof Error ? e.message : String(e)
		}));
		if (reply && !reply.ok) {
			setLaunchStep(name, 'failed', reply.error);
			launch = { ...launch!, status: 'failed' };
			return;
		}
		setLaunchStep(name, 'completed');
	}
	launch = { ...launch!, status: 'completed' };
}

export async function fetchSetupLaunchStatus(): Promise<SetupLaunchState> {
	if (launch) return launch;
	const { status } = await pollSetupStatus();
	return { status: status === 'setup' ? 'idle' : 'completed', phase: null, steps: [], updated_at: null };
}

/**
 * What the wizard watches while it is open: the realm's ``status`` (a public query), and this page's own launch.
 * Not ``setup_state``: that is an update, paid in cycles, and its reply carries the branding images (up to 2 MB).
 */
export async function pollSetupStatus(): Promise<{ status: string; launch: SetupLaunchState | null }> {
	const reply = await must(setupRead('status'));
	return { status: reply.status, launch };
}

/** Start applying the draft in the background; fetchSetupLaunchStatus reports its progress. */
export async function startSetupLaunch(): Promise<SetupLaunchResult> {
	const stored = loadDraft();
	if (!stored.draft.codex?.package) {
		return { success: false, error: 'Choose a codex before launching' };
	}
	if (launch?.status === 'running') return { success: true, launch };
	launch = {
		status: 'running',
		phase: null,
		updated_at: String(Date.now()),
		steps: LAUNCH_PHASES.map(({ name }) => ({ name, status: 'pending' as const, error: null }))
	};
	void runLaunch(stored);
	return { success: true, launch };
}

export { LAUNCH_STATUS_POLL_MS };

/** Open the realm (``setup_launch``); when the call's outcome is lost, poll the setup state instead. */
export async function completeSetup(options?: {
	rawCallGraceMs?: number;
	pollTimeoutMs?: number;
	pollIntervalMs?: number;
}): Promise<SetupActionResult> {
	const { settled, result, error } = await raceWithGrace(
		setupRun('setup_launch'),
		options?.rawCallGraceMs ?? RAW_COMPLETE_CALL_GRACE_MS
	);
	if (settled && error === undefined) return actionResult(result!, { status: result!.ok ? result!.status : undefined });
	if (settled && !isAmbiguousInstallError(error)) throw error;
	await pollUntilSetupComplete(options?.pollTimeoutMs, options?.pollIntervalMs);
	return { success: true };
}
