import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';

type Op = (args: Record<string, unknown>) => unknown;

const { ops, read, run, registry } = vi.hoisted(() => {
	const ops: Record<string, Op> = {};
	const call = async (name: string, args: Record<string, unknown> = {}) => ops[name](args);
	return {
		ops,
		read: vi.fn(call),
		run: vi.fn(call),
		registry: {
			listRegistryCodices: vi.fn(),
			getExtensionManifest: vi.fn(),
			listRegistryExtensions: vi.fn(),
			getReleaseListText: vi.fn(),
			// The latest versions of the ids asked for, from what the registry lists (file-registry-client.latestVersions).
			latestVersions: vi.fn()
		}
	};
});

registry.latestVersions.mockImplementation(async (_registry: string, _category: string, ids: Iterable<string>) => {
	const wanted = new Set(ids);
	const listed = ((await registry.listRegistryExtensions()) ?? []) as { ext_id: string; latest: string }[];
	return new Map(listed.filter((e) => wanted.has(e.ext_id)).map((e) => [e.ext_id, e.latest]));
});

let actorReadyResolve: () => void;
const backendActorReady = new Promise<void>((resolve) => {
	actorReadyResolve = resolve;
});

vi.mock('$lib/canisters', () => ({
	backendActorReady,
	// Simulates the production hang: backendReady never settles during boot.
	backendReady: new Promise(() => {})
}));

vi.mock('$lib/realm', () => ({
	read,
	run,
	must: async (reply: Promise<{ ok: boolean; error?: string }>) => {
		const out = await reply;
		if (!out.ok) throw new Error(out.error);
		return out;
	}
}));

vi.mock('$lib/file-registry-client', () => ({
	...registry,
	getFileRegistryCanisterIds: () => []
}));

const ledgerDecimals = vi.hoisted(() => vi.fn(async (_ledger: string) => 8));
vi.mock('./ledgerSymbol', () => ({
	lookupLedgerSymbol: vi.fn().mockResolvedValue('AAA'),
	lookupLedgerDecimals: ledgerDecimals
}));

import coreExtensions from '../../../../../core-extensions.json';

/** A realm with every core extension but public_dashboard, and a registry that publishes it and zone_selector. */
function extensionsMissing(missing = ['public_dashboard']) {
	const installed = coreExtensions.core_extensions.filter((id) => !missing.includes(id));
	registry.getExtensionManifest.mockResolvedValue({ dependencies: ['voting', 'zone_selector'] });
	registry.listRegistryExtensions.mockResolvedValue([
		{ ext_id: 'public_dashboard', versions: ['1.3.12'], latest: '1.3.12', manifest: null },
		{ ext_id: 'zone_selector', versions: ['1.5.0'], latest: '1.5.0', manifest: null }
	]);
	return {
		extension_list: () => ({ ok: true, extensions: installed.map((id) => ({ id })), next: null }),
		extension_install: () => ({ ok: true })
	};
}

function setupState(overrides: Record<string, unknown> = {}) {
	return {
		ok: true,
		status: 'setup',
		founder: 'founder-principal',
		done: ['install'],
		todo: ['realm'],
		realm: {
			name: 'Agora',
			manifesto: '',
			welcome_message: '',
			token_canister_id: '',
			file_registry_canister_id: 'registry-id',
			...overrides
		}
	};
}

function codexStatus(codex: { id: string; version: string } | null = null) {
	return { ok: true, codex, history: [], next: null };
}

function useOps(overrides: Record<string, Op> = {}) {
	for (const key of Object.keys(ops)) delete ops[key];
	Object.assign(
		ops,
		{
			setup_state: () => setupState(),
			codex_status: () => codexStatus(),
			status: () => ({ ok: true, version: 'v0.8.4', installs_by_checksum: true }),
			token_catalog: () => ({ ok: true, tokens: [{ symbol: 'AAA', ledger: 'aaa-ledger', decimals: 8 }] }),
			realm_info: () => ({ ok: true, realm: { status: 'alpha' } })
		},
		overrides
	);
}

beforeEach(() => {
	vi.resetModules();
	read.mockClear();
	run.mockClear();
	registry.getReleaseListText.mockReset();
	registry.getReleaseListText.mockResolvedValue(null); // a registry that holds no list of the release
	useOps();
	actorReadyResolve();
});

describe('fetchSetupState', () => {
	it('resolves once backendActorReady settles even if backendReady is still pending', async () => {
		useOps({ codex_status: () => codexStatus({ id: 'syntropia@1.0.0', version: '1.0.0' }) });
		const { fetchSetupState } = await import('./api');
		const state = await fetchSetupState();

		expect(state).toMatchObject({
			status: 'setup',
			creator: 'founder-principal',
			is_caller_authorized: true,
			codex: { package: 'syntropia', version: '1.0.0' },
			token: null,
			realm_name: 'Agora'
		});
		expect(run).toHaveBeenCalledWith('setup_state', {});
	});

	it("carries the root department's policy as setup_state gives it", async () => {
		const root = { department: 'Administration', policy: { m: 1, n: 1 }, decided: false, chosen_by: '', shown: '1 of 1' };
		useOps({ setup_state: () => ({ ...setupState(), root_policy: root }) });
		const { fetchSetupState } = await import('./api');
		expect((await fetchSetupState()).root_policy).toEqual(root);
	});

	it("carries the realm's voting rules and who chose each, as codex_status shows them", async () => {
		const rules = {
			voting_window: { value: 10 * 86400, chosen_by: 'governance' },
			voting_threshold: { value: 50_000_000, chosen_by: '' },
			voting_quorum: { value: 30_000_000, chosen_by: 'governance' }
		};
		useOps({ codex_status: () => ({ ...codexStatus(), governance: { applied: [], unused: [], rules } }) });
		const { fetchSetupState } = await import('./api');
		expect((await fetchSetupState()).voting_rules).toEqual(rules);
		useOps();
		expect((await fetchSetupState()).voting_rules).toBeUndefined(); // a release that does not show them
	});

	it('falls back to the public realm status for a caller who may not configure the realm', async () => {
		useOps({ setup_state: () => ({ ok: false, error: 'setup_state needs realm.configure' }) });
		const { fetchSetupState } = await import('./api');
		const state = await fetchSetupState();

		expect(state.status).toBe('alpha');
		expect(state.is_caller_authorized).toBe(false);
	});
});

describe('pollSetupStatus', () => {
	it("watches the realm with the public status query, never the paid setup_state", async () => {
		useOps({ status: () => ({ ok: true, status: 'setup', name: 'Agora' }) });
		const { pollSetupStatus } = await import('./api');
		expect(await pollSetupStatus()).toEqual({ status: 'setup', launch: null });
		expect(read.mock.calls.map(([name]) => name)).toEqual(['status']);
		expect(run).not.toHaveBeenCalled();
	});

	it("is what the open wizard's timer calls", () => {
		const page = readFileSync(
			join(dirname(fileURLToPath(import.meta.url)), '../../routes/(no-sidebar)/setup/+page.svelte'),
			'utf8'
		);
		const timer = page.slice(page.indexOf('const timer = setInterval('), page.indexOf('}, 8000);'));
		expect(timer).toContain('pollSetupStatus()');
		expect(timer).not.toContain('fetchSetupState');
	});
});

describe('listAvailableCodices', () => {
	it('lists the registry codices the wizard offers, with their manifest names', async () => {
		registry.listRegistryCodices.mockResolvedValue([
			{ codex_id: 'syntropia', versions: ['1.0.0'], latest: '1.0.0' },
			{ codex_id: 'common', versions: ['1.0.0'], latest: '1.0.0' }
		]);
		registry.getExtensionManifest.mockResolvedValue({ name: 'Syntropia', description: 'A codex' });
		const { listAvailableCodices } = await import('./api');

		expect(await listAvailableCodices()).toEqual([
			{ id: 'syntropia', versions: ['1.0.0'], name: 'Syntropia', description: 'A codex', repository: '' }
		]);
		expect(registry.listRegistryCodices).toHaveBeenCalledWith('registry-id');
	});
});

describe('codexVoting', () => {
	it('reads the voting rules the chosen version of the codex declares, 0 included', async () => {
		const { codexVoting } = await import('./api');
		registry.getExtensionManifest.mockResolvedValue({ governance: { quorum_percent: 20, voting_window_days: 14 } });
		expect(await codexVoting({ package: 'agora', version: '1.4.2' })).toEqual({
			quorumPercent: 20,
			windowDays: 14,
			thresholdPercent: null
		});
		expect(registry.getExtensionManifest).toHaveBeenCalledWith('registry-id', 'agora', '1.4.2');
		registry.getExtensionManifest.mockResolvedValue({ governance: { quorum_percent: 0 } });
		expect(await codexVoting({ package: 'agora', version: '1.4.2' })).toEqual({
			quorumPercent: 0,
			windowDays: null,
			thresholdPercent: null
		});
	});

	it('tells a codex that declares none from a manifest that could not be read', async () => {
		const { codexVoting } = await import('./api');
		registry.getExtensionManifest.mockResolvedValue({ governance: { approval_threshold: 0.5 } });
		expect(await codexVoting({ package: 'layered', version: '1.0.0' })).toEqual({
			quorumPercent: null,
			windowDays: null,
			thresholdPercent: 50
		});
		registry.getExtensionManifest.mockResolvedValue(null);
		expect(await codexVoting({ package: 'layered', version: '1.0.0' })).toBeNull();
	});
});

describe('installSetupCodex', () => {
	beforeEach(() => {
		vi.useFakeTimers();
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	it('installs through codex_install', async () => {
		useOps({ codex_install: () => ({ ok: true, codex: 'syntropia@1.0.0' }) });
		const { installSetupCodex } = await import('./api');
		const result = await installSetupCodex({ package: 'syntropia', version: '1.0.0' });

		expect(result).toMatchObject({ success: true, resolved_version: '1.0.0' });
		expect(run).toHaveBeenCalledWith('codex_install', { codex: 'syntropia', version: '1.0.0' });
	});

	it('polls setup state when the install call throws an ambiguous error', async () => {
		let reads = 0;
		useOps({
			codex_install: () => {
				throw new Error('Call was returned undefined');
			},
			codex_status: () => {
				reads += 1;
				return codexStatus(reads >= 2 ? { id: 'syntropia@1.0.0', version: '1.0.0' } : null);
			}
		});
		const { installSetupCodex } = await import('./api');
		const promise = installSetupCodex(
			{ package: 'syntropia', version: '1.0.0' },
			{ rawCallGraceMs: 100, pollIntervalMs: 50 }
		);
		await vi.advanceTimersByTimeAsync(100);
		await vi.advanceTimersByTimeAsync(50);

		expect((await promise).success).toBe(true);
		expect(reads).toBeGreaterThanOrEqual(2);
	});

	it('surfaces refusals without polling', async () => {
		useOps({ codex_install: () => ({ ok: false, error: 'approval denied' }) });
		const { installSetupCodex } = await import('./api');
		const result = await installSetupCodex(
			{ package: 'syntropia', version: '1.0.0' },
			{ rawCallGraceMs: 100 }
		);

		expect(result).toEqual({ success: false, error: 'approval denied' });
		expect(read).not.toHaveBeenCalledWith('codex_status', expect.anything());
	});

	it('throws on non-ambiguous install errors without polling', async () => {
		useOps({
			codex_install: () => {
				throw new Error('Network error');
			}
		});
		const { installSetupCodex } = await import('./api');

		await expect(
			installSetupCodex({ package: 'syntropia', version: '1.0.0' }, { rawCallGraceMs: 100 })
		).rejects.toThrow('Network error');
		expect(read).not.toHaveBeenCalledWith('codex_status', expect.anything());
	});
});

describe('completeSetup', () => {
	beforeEach(() => {
		vi.useFakeTimers();
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	it('polls setup state when the launch call never settles', async () => {
		let reads = 0;
		useOps({
			setup_launch: () => new Promise(() => {}),
			setup_state: () => {
				reads += 1;
				return { ...setupState(), status: reads >= 2 ? 'alpha' : 'setup' };
			}
		});
		const { completeSetup } = await import('./api');
		const promise = completeSetup({ rawCallGraceMs: 100, pollIntervalMs: 50 });
		await vi.advanceTimersByTimeAsync(100);
		await vi.advanceTimersByTimeAsync(50);

		expect(await promise).toEqual({ success: true });
	});

	it('returns refusals without polling', async () => {
		useOps({ setup_launch: () => ({ ok: false, error: 'name the realm first' }) });
		const { completeSetup } = await import('./api');
		const result = await completeSetup({ rawCallGraceMs: 100 });

		expect(result).toEqual({ success: false, error: 'name the realm first' });
		expect(run).not.toHaveBeenCalledWith('setup_state', expect.anything());
	});
});

describe('pollUntilCodexInstalled', () => {
	beforeEach(() => {
		vi.useFakeTimers();
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	it('succeeds on a final setup-state check after the poll deadline', async () => {
		let reads = 0;
		useOps({
			codex_status: () => {
				reads += 1;
				return codexStatus(reads >= 3 ? { id: 'syntropia@1.0.0', version: '1.0.0' } : null);
			}
		});
		const { pollUntilCodexInstalled } = await import('./api');
		const promise = pollUntilCodexInstalled('syntropia', '1.0.0', 100, 50);
		await vi.advanceTimersByTimeAsync(100);
		await promise;

		expect(reads).toBe(3);
	});

	it('throws a 40-minute timeout error when the final check still has no codex', async () => {
		const { pollUntilCodexInstalled } = await import('./api');
		const timeoutMs = 40 * 60 * 1_000;
		const promise = pollUntilCodexInstalled('syntropia', '1.0.0', timeoutMs, 5_000);
		const expectation = expect(promise).rejects.toThrow(
			/Codex installation timed out after 40 minutes/
		);
		await vi.advanceTimersByTimeAsync(timeoutMs);
		await expectation;
	});
});

/** A fresh browser's storage: another origin, or the portal's frame, starts with one. ``quota``: the most it keeps. */
function useStorage(quota = Infinity) {
	const store = new Map<string, string>();
	vi.stubGlobal('localStorage', {
		getItem: (key: string) => store.get(key) ?? null,
		setItem: (key: string, value: string) => {
			if (value.length > quota) throw new DOMException('The quota has been exceeded.', 'QuotaExceededError');
			store.set(key, value);
		}
	});
}

/**
 * A realm in setup that keeps the branding setup_step gives it, as the backend does: only the fields sent (the call
 * goes as JSON, which drops an undefined one) are set, and setup_state shows them.
 */
function brandingRealm(overrides: Record<string, Op> = {}) {
	const realm: Record<string, unknown> = { logo_url: '', background_image_url: '', primary_color: '' };
	useOps({
		...extensionsMissing([]),
		codex_install: () => ({ ok: true }),
		setup_step: ({ step, ...values }) => {
			if (step === 'branding') Object.assign(realm, JSON.parse(JSON.stringify(values)));
			return { ok: true };
		},
		setup_state: () => setupState(realm),
		realm_image: ({ image }) => ({ ok: true, image, value: realm[image as string] }),
		setup_launch: () => ({ ok: true, status: 'alpha' }),
		...overrides
	});
	return realm;
}

const LOGO = `data:image/png;base64,${'L'.repeat(400)}`;
const BACKGROUND = `data:image/jpeg;base64,${'B'.repeat(400)}`;
const CODEX = { package: 'syntropia', version: '1.0.0' };

describe('setup draft and launch', () => {
	beforeEach(() => {
		useStorage();
	});

	afterEach(() => {
		vi.unstubAllGlobals();
	});

	it('keeps the draft and its images in this browser', async () => {
		brandingRealm();
		const { saveSetupDraft, fetchSetupDraftAsset } = await import('./api');
		const saved = await saveSetupDraft({
			codex: { package: 'syntropia', version: '1.0.0' },
			branding: { logo_data_url: 'data:image/png;base64,AA', colors: { primary: '#1E6B52' } }
		});

		expect(saved.draft).toMatchObject({
			codex: { package: 'syntropia' },
			branding: { logo: true, colors: { primary: '#1E6B52' } }
		});
		expect(await fetchSetupDraftAsset('logo')).toBe('data:image/png;base64,AA');
		expect(await fetchSetupDraftAsset('background')).toBeNull();
	});

	it('gives the realm the images when the founder saves them, so a launch from a fresh browser keeps them', async () => {
		const realm = brandingRealm();
		const { saveSetupDraft, startSetupLaunch, fetchSetupLaunchStatus, fetchSetupState } = await import('./api');
		await saveSetupDraft({ codex: CODEX, branding: { logo_data_url: LOGO, background_data_url: BACKGROUND } });
		expect(realm).toMatchObject({ logo_url: LOGO, background_image_url: BACKGROUND });

		// The founder goes on in another browser, or inside the portal's frame: this storage holds no image.
		useStorage();
		await saveSetupDraft({ codex: CODEX, token: 'AAA', branding: { colors: { primary: '#1E6B52' } } });
		// The wizard shows the images the realm holds.
		expect((await fetchSetupState()).branding).toMatchObject({
			logo_data_url: LOGO,
			background_data_url: BACKGROUND
		});
		await startSetupLaunch();
		await vi.waitFor(async () => expect((await fetchSetupLaunchStatus()).status).toBe('completed'));

		expect(realm).toEqual({ logo_url: LOGO, background_image_url: BACKGROUND, primary_color: '#1E6B52' });
		const launchBranding = run.mock.calls.filter(([name, args]) => name === 'setup_step' && args?.step === 'branding');
		expect(launchBranding.at(-1)?.[1]).toEqual({ step: 'branding', primary_color: '#1E6B52' });
	});

	it('gives the realm the images when this browser has no room to keep them', async () => {
		useStorage(LOGO.length);
		const realm = brandingRealm();
		const { saveSetupDraft, startSetupLaunch, fetchSetupLaunchStatus } = await import('./api');

		const saved = await saveSetupDraft({
			codex: CODEX,
			branding: { logo_data_url: LOGO, background_data_url: BACKGROUND }
		});
		expect(saved).toMatchObject({ success: true, draft: { branding: { logo: true, background: true } } });
		await startSetupLaunch();
		await vi.waitFor(async () => expect((await fetchSetupLaunchStatus()).status).toBe('completed'));

		expect(realm).toMatchObject({ logo_url: LOGO, background_image_url: BACKGROUND });
	});

	it('tells the founder when this browser cannot keep the draft at all', async () => {
		useStorage(0);
		brandingRealm();
		const { saveSetupDraft } = await import('./api');

		const saved = await saveSetupDraft({ codex: CODEX, branding: { logo_data_url: LOGO } });
		expect(saved.success).toBe(false);
		expect(saved.error).toMatch(/could not keep the setup draft.*quota has been exceeded/i);
	});

	it("shows the realm's refusal of an image and keeps nothing of it", async () => {
		const realm = brandingRealm({
			setup_step: () => ({ ok: false, error: 'logo_url is above 960,000 characters (an image of about 700 KiB)' })
		});
		const { saveSetupDraft, fetchSetupDraftAsset } = await import('./api');

		expect(await saveSetupDraft({ codex: CODEX, branding: { logo_data_url: LOGO } })).toEqual({
			success: false,
			error: 'logo_url is above 960,000 characters (an image of about 700 KiB)'
		});
		expect(realm.logo_url).toBe('');
		expect(await fetchSetupDraftAsset('logo')).toBeNull();
	});

	it('sends the realm an image once, not again with every save', async () => {
		brandingRealm();
		const { saveSetupDraft } = await import('./api');
		await saveSetupDraft({ codex: CODEX, branding: { logo_data_url: LOGO, background_data_url: BACKGROUND } });
		await saveSetupDraft({ branding: { logo_data_url: LOGO, background_data_url: BACKGROUND } });
		await saveSetupDraft({ branding: { logo_data_url: LOGO, background_data_url: `${BACKGROUND}A` } });

		const sent = run.mock.calls.filter(([name]) => name === 'setup_step').map(([, args]) => args);
		expect(sent).toEqual([
			{ step: 'branding', logo_url: LOGO, background_image_url: BACKGROUND },
			{ step: 'branding', background_image_url: `${BACKGROUND}A` }
		]);
	});

	it("launches with the realm's image, not an older one this browser cached", async () => {
		const realm = brandingRealm();
		const { saveSetupDraft, startSetupLaunch, fetchSetupLaunchStatus } = await import('./api');
		await saveSetupDraft({ codex: CODEX, branding: { logo_data_url: LOGO, background_data_url: BACKGROUND } });
		// The founder replaces the logo in another browser, then comes back here and launches.
		realm.logo_url = `${LOGO}Y`;
		await startSetupLaunch();
		await vi.waitFor(async () => expect((await fetchSetupLaunchStatus()).status).toBe('completed'));

		expect(realm).toMatchObject({ logo_url: `${LOGO}Y`, background_image_url: BACKGROUND });
		const launchBranding = run.mock.calls.filter(([name, args]) => name === 'setup_step' && args?.step === 'branding');
		expect(launchBranding.at(-1)?.[1]).toEqual({ step: 'branding' });
	});

	it('launches with the cached images where the realm has none (a draft an older release kept)', async () => {
		const realm = brandingRealm();
		localStorage.setItem(
			'realm_setup_draft:',
			JSON.stringify({ draft: { codex: CODEX, branding: { logo: true } }, assets: { logo: LOGO } })
		);
		const { startSetupLaunch, fetchSetupLaunchStatus } = await import('./api');
		await startSetupLaunch();
		await vi.waitFor(async () => expect((await fetchSetupLaunchStatus()).status).toBe('completed'));

		expect(realm).toMatchObject({ logo_url: LOGO, background_image_url: '' });
	});

	it('keeps a save made while an image is on its way to the realm', async () => {
		let arrive = () => {};
		brandingRealm({
			setup_step: () => new Promise((resolve) => (arrive = () => resolve({ ok: true })))
		});
		const { saveSetupDraft } = await import('./api');
		const withImage = saveSetupDraft({ codex: CODEX, branding: { logo_data_url: LOGO } });
		await vi.waitFor(() => expect(run).toHaveBeenCalledWith('setup_step', expect.anything()));
		await saveSetupDraft({ identity: { manifesto: 'We share' } });
		arrive();
		await withImage;

		const stored = JSON.parse(localStorage.getItem('realm_setup_draft:') ?? 'null');
		expect(stored.draft).toMatchObject({ identity: { manifesto: 'We share' }, branding: { logo: true } });
	});

	it('applies the draft step by step, then opens the realm', async () => {
		useOps({
			...extensionsMissing(),
			codex_install: () => ({ ok: true }),
			setup_step: () => ({ ok: true }),
			setup_launch: () => ({ ok: true, status: 'alpha' })
		});
		const { saveSetupDraft, startSetupLaunch, fetchSetupLaunchStatus } = await import('./api');
		await saveSetupDraft({
			codex: { package: 'syntropia', version: '1.0.0' },
			token: 'AAA',
			identity: { manifesto: 'We share', terms: 'Be kind.' }
		});

		expect((await startSetupLaunch()).launch?.status).toBe('running');
		await vi.waitFor(async () => expect((await fetchSetupLaunchStatus()).status).toBe('completed'));

		const calls = run.mock.calls.filter(([name]) => name !== 'setup_state');
		expect(calls).toEqual([
			// the missing core extension, then the codex's dependency the realm lacks, each at its latest version
			['extension_install', { extension: 'public_dashboard', version: '1.3.12' }],
			['extension_install', { extension: 'zone_selector', version: '1.5.0' }],
			['codex_install', { codex: 'syntropia', version: '1.0.0' }],
			[
				'setup_step',
				{
					step: 'tokens',
					token_canister_id: 'aaa-ledger',
					accounting_currency: 'AAA',
					accounting_currency_decimals: 8
				}
			],
			['setup_step', expect.objectContaining({ step: 'branding' })],
			['setup_step', expect.objectContaining({ step: 'realm', manifesto: 'We share', terms: 'Be kind.' })],
			['setup_launch', {}]
		]);
	});

	it('gives the realm its currency in the decimals of the ledger, not those it was told', async () => {
		useOps({ setup_step: () => ({ ok: true }) });
		ledgerDecimals.mockImplementationOnce(async () => 6);
		const { configureSetupToken } = await import('./api');
		await configureSetupToken({ token_canister_id: 'six-ledger', symbol: 'USDX', decimals: 8 });
		expect(ledgerDecimals).toHaveBeenCalledWith('six-ledger');
		expect(run).toHaveBeenCalledWith('setup_step', {
			step: 'tokens',
			token_canister_id: 'six-ledger',
			accounting_currency: 'USDX',
			accounting_currency_decimals: 6
		});

		run.mockClear();
		ledgerDecimals.mockImplementationOnce(async () => {
			throw new Error('IC0503');
		});
		await configureSetupToken({ token_canister_id: 'quiet-ledger', symbol: 'QQQ', decimals: 2 });
		expect(run).toHaveBeenCalledWith('setup_step', expect.objectContaining({ accounting_currency_decimals: 2 }));
	});

	it('gives the realm the languages the founder chose, the primary one first', async () => {
		useOps({
			...extensionsMissing([]),
			codex_install: () => ({ ok: true }),
			setup_step: () => ({ ok: true }),
			setup_launch: () => ({ ok: true, status: 'alpha' })
		});
		const { saveSetupDraft, startSetupLaunch, fetchSetupLaunchStatus } = await import('./api');
		await saveSetupDraft({
			codex: { package: 'syntropia', version: '1.0.0' },
			token: 'AAA',
			identity: { manifesto: 'We share' },
			languages: { languages: ['en', 'ca', 'es'], primary_language: 'ca' }
		});

		await startSetupLaunch();
		await vi.waitFor(async () => expect((await fetchSetupLaunchStatus()).status).toBe('completed'));

		const realmStep = run.mock.calls.find(([name, args]) => name === 'setup_step' && args?.step === 'realm');
		expect(realmStep?.[1]).toEqual(
			expect.objectContaining({ step: 'realm', manifesto: 'We share', languages: ['ca', 'en', 'es'] })
		);
	});

	it('launches with an empty root only when the founder asked for one', async () => {
		useOps({
			...extensionsMissing([]),
			codex_install: () => ({ ok: true }),
			setup_step: () => ({ ok: true }),
			setup_launch: () => ({ ok: true, status: 'alpha', empty_root: true })
		});
		const { saveSetupDraft, startSetupLaunch, fetchSetupLaunchStatus } = await import('./api');
		await saveSetupDraft({ codex: { package: 'syntropia', version: '1.0.0' }, token: 'AAA', empty_root: true });

		await startSetupLaunch();
		await vi.waitFor(async () => expect((await fetchSetupLaunchStatus()).status).toBe('completed'));

		expect(run.mock.calls.filter(([name]) => name === 'setup_launch')).toEqual([['setup_launch', { empty_root: true }]]);
	});

	it('leaves the realm its languages when the founder chose none', async () => {
		const { launchLanguages } = await import('./api');
		expect(launchLanguages(undefined)).toBeUndefined();
		expect(launchLanguages({ languages: [], primary_language: 'en' })).toBeUndefined();
		expect(launchLanguages({ languages: ['es', 'en'] })).toEqual(['es', 'en']);
		expect(launchLanguages({ languages: ['es', 'en'], primary_language: 'fr' })).toEqual(['es', 'en']);
	});

	it('sets the voting window the founder chose before opening the realm', async () => {
		useOps({
			...extensionsMissing([]),
			codex_install: () => ({ ok: true }),
			setup_step: () => ({ ok: true }),
			governance_update: () => ({ ok: true }),
			setup_launch: () => ({ ok: true, status: 'alpha' })
		});
		const { saveSetupDraft, startSetupLaunch, fetchSetupLaunchStatus } = await import('./api');
		await saveSetupDraft({
			codex: { package: 'syntropia', version: '1.0.0' },
			token: 'AAA',
			governance: { voting_window: 0 }
		});

		await startSetupLaunch();
		await vi.waitFor(async () => expect((await fetchSetupLaunchStatus()).status).toBe('completed'));

		const names = run.mock.calls.map(([name]) => name).filter((name) => name !== 'setup_state');
		expect(names.slice(-2)).toEqual(['governance_update', 'setup_launch']);
		expect(run.mock.calls.find(([name]) => name === 'governance_update')?.[1]).toEqual({ voting_window: 0 });
	});

	it('sets the quorum the founder chose, after the codex is installed, before opening the realm', async () => {
		useOps({
			...extensionsMissing([]),
			codex_install: () => ({ ok: true }),
			setup_step: () => ({ ok: true }),
			governance_update: () => ({ ok: true }),
			setup_launch: () => ({ ok: true, status: 'alpha' })
		});
		const { saveSetupDraft, startSetupLaunch, fetchSetupLaunchStatus } = await import('./api');
		await saveSetupDraft({
			codex: { package: 'layered', version: '1.0.0' },
			token: 'AAA',
			governance: { voting_window: 3 * 86400, voting_quorum: 0 }
		});

		await startSetupLaunch();
		await vi.waitFor(async () => expect((await fetchSetupLaunchStatus()).status).toBe('completed'));

		const names = run.mock.calls.map(([name]) => name).filter((name) => name !== 'setup_state');
		expect(names.indexOf('codex_install')).toBeLessThan(names.indexOf('governance_update'));
		expect(run.mock.calls.find(([name]) => name === 'governance_update')?.[1]).toEqual({
			voting_window: 3 * 86400,
			voting_quorum: 0
		});
	});

	it('sends no voting rule when the founder chose none, as when the codex could not be read', async () => {
		useOps({
			...extensionsMissing([]),
			codex_install: () => ({ ok: true }),
			setup_step: () => ({ ok: true }),
			governance_update: () => ({ ok: true }),
			setup_launch: () => ({ ok: true, status: 'alpha' })
		});
		const { saveSetupDraft, startSetupLaunch, fetchSetupLaunchStatus } = await import('./api');
		await saveSetupDraft({
			codex: { package: 'agora', version: '1.4.2' },
			token: 'AAA',
			governance: {}
		});

		await startSetupLaunch();
		await vi.waitFor(async () => expect((await fetchSetupLaunchStatus()).status).toBe('completed'));

		const names = run.mock.calls.map(([name]) => name);
		expect(names).toContain('setup_launch');
		expect(names).not.toContain('governance_update');
	});

	it('keeps whether the founder changed the window in the draft, and never sends it', async () => {
		useOps({
			...extensionsMissing([]),
			codex_install: () => ({ ok: true }),
			setup_step: () => ({ ok: true }),
			governance_update: () => ({ ok: true }),
			setup_launch: () => ({ ok: true, status: 'alpha' })
		});
		const { saveSetupDraft, startSetupLaunch, fetchSetupLaunchStatus } = await import('./api');
		await saveSetupDraft({
			codex: { package: 'agora', version: '1.4.2' },
			token: 'AAA',
			governance: { voting_window: 3 * 86400, window_chosen: true }
		});

		await startSetupLaunch();
		await vi.waitFor(async () => expect((await fetchSetupLaunchStatus()).status).toBe('completed'));

		expect(run.mock.calls.find(([name]) => name === 'governance_update')?.[1]).toEqual({
			voting_window: 3 * 86400
		});
	});

	it("sets the root's policy the founder picked after the voting rules, and nothing when none is picked", async () => {
		useOps({
			...extensionsMissing([]),
			setup_state: () => ({ ...setupState(), root_policy: { department: 'Administration' } }),
			codex_install: () => ({ ok: true }),
			setup_step: () => ({ ok: true }),
			governance_update: () => ({ ok: true }),
			department_set_policy: () => ({ ok: true }),
			setup_launch: () => ({ ok: true, status: 'alpha' })
		});
		const { saveSetupDraft, startSetupLaunch, fetchSetupLaunchStatus } = await import('./api');
		await saveSetupDraft({
			codex: { package: 'agora', version: '1.4.2' },
			token: 'AAA',
			governance: { voting_quorum: 20_000_000 },
			root_policy: { m: 1, n: 1, threshold_of: 'cast' }
		});
		await startSetupLaunch();
		await vi.waitFor(async () => expect((await fetchSetupLaunchStatus()).status).toBe('completed'));
		const names = run.mock.calls.map(([name]) => name).filter((name) => name !== 'setup_state');
		expect(names.slice(-3)).toEqual(['governance_update', 'department_set_policy', 'setup_launch']);
		expect(run.mock.calls.find(([name]) => name === 'department_set_policy')?.[1]).toEqual({
			department: 'Administration',
			m: 1,
			n: 1,
			threshold_of: 'cast'
		});
	});

	it('says what to do when the realm refuses to launch without a quorum', async () => {
		useOps({
			...extensionsMissing([]),
			codex_install: () => ({ ok: true }),
			setup_step: () => ({ ok: true }),
			setup_launch: () => ({
				ok: false,
				error: 'nobody has decided the quorum of realm-wide votes: install a codex that declares one, ...'
			})
		});
		const { saveSetupDraft, startSetupLaunch, fetchSetupLaunchStatus } = await import('./api');
		const { founderLaunchError } = await import('./wizardLogic');
		await saveSetupDraft({ codex: { package: 'layered', version: '1.0.0' }, token: 'AAA' });

		await startSetupLaunch();
		await vi.waitFor(async () => expect((await fetchSetupLaunchStatus()).status).toBe('failed'));

		const failed = (await fetchSetupLaunchStatus()).steps.find((step) => step.status === 'failed');
		expect(failed?.name).toBe('complete');
		expect(founderLaunchError(failed?.error)).toMatch(/Enter one under "Quorum" in the review/);
	});

	it('stops before the codex when an extension the realm needs is not published', async () => {
		useOps({ ...extensionsMissing(['public_dashboard', 'vault']), codex_install: () => ({ ok: true }) });
		const { saveSetupDraft, startSetupLaunch, fetchSetupLaunchStatus } = await import('./api');
		await saveSetupDraft({ codex: { package: 'syntropia', version: '1.0.0' } });

		await startSetupLaunch();
		await vi.waitFor(async () => expect((await fetchSetupLaunchStatus()).status).toBe('failed'));

		const launch = await fetchSetupLaunchStatus();
		expect(launch.steps[0]).toEqual({
			name: 'install_extensions',
			status: 'failed',
			error: "vault is not published in the realm's file registry"
		});
		expect(run.mock.calls.map(([name]) => name)).not.toContain('codex_install');
	});

	it('refuses to launch without a codex', async () => {
		const { startSetupLaunch } = await import('./api');
		expect(await startSetupLaunch()).toEqual({
			success: false,
			error: 'Choose a codex before launching'
		});
	});
});

describe('isAmbiguousInstallError', () => {
	it('detects agent-js ambiguous sync-call failures', async () => {
		const { isAmbiguousInstallError } = await import('./api');
		expect(isAmbiguousInstallError(new Error('Call was returned undefined'))).toBe(true);
		expect(
			isAmbiguousInstallError(new Error('Cannot determine if the call was successful'))
		).toBe(true);
		expect(isAmbiguousInstallError(new Error('Network error'))).toBe(false);
	});
});


describe('the list of the packages of the realm\'s release', () => {
	beforeEach(() => {
		useStorage();
	});

	afterEach(() => {
		vi.unstubAllGlobals();
	});

	const D = (c: string) => 'sha256:' + c.repeat(64);
	const LIST = {
		format: 'realms-gos/packages-lock 1',
		gos_version: '0.8.4',
		packages: [
			{ id: 'syntropia', kind: 'codex', version: '1.2.0', digest: D('1') },
			{ id: 'public_dashboard', kind: 'extension', version: '1.3.11', digest: D('2') },
			{ id: 'voting', kind: 'extension', version: '1.14.2', digest: D('3') },
			{ id: 'zone_selector', kind: 'extension', version: '1.4.0', digest: D('4') }
		]
	};
	const pinned = (digests: string[]) => () => setupState({ trusted_approvers: digests });

	it('is read from release/<the status version without its v>/', async () => {
		registry.getReleaseListText.mockResolvedValue(JSON.stringify(LIST));
		useOps({ setup_state: pinned([]) });
		const { realmReleaseList } = await import('./api');
		const release = await realmReleaseList();
		expect(registry.getReleaseListText).toHaveBeenCalledWith('registry-id', '0.8.4');
		expect(release?.list.packages.get('voting')).toEqual({ kind: 'extension', version: '1.14.2', digest: D('3') });
	});

	it('offers only the codices it lists, at the listed version, asking for them and reading no listing', async () => {
		registry.getReleaseListText.mockResolvedValue(JSON.stringify(LIST));
		registry.listRegistryCodices.mockClear();
		registry.listRegistryCodices.mockResolvedValue([
			{ codex_id: 'syntropia', versions: ['1.1.0', '1.2.0', '1.3.0'], latest: '1.3.0' },
			{ codex_id: 'dominion', versions: ['1.0.1'], latest: '1.0.1' }
		]);
		registry.getExtensionManifest.mockResolvedValue({ name: 'Syntropia' });
		const { listAvailableCodices } = await import('./api');
		const offered = await listAvailableCodices();
		expect(offered.map((c) => [c.id, c.versions])).toEqual([['syntropia', ['1.2.0']]]);
		expect(registry.getExtensionManifest).toHaveBeenCalledWith('registry-id', 'syntropia', '1.2.0');
		expect(registry.listRegistryCodices).not.toHaveBeenCalled();
	});

	it('leaves out a codex it lists that the registry does not hold at the listed version', async () => {
		registry.getReleaseListText.mockResolvedValue(JSON.stringify(LIST));
		registry.getExtensionManifest.mockResolvedValue(null);
		const { listAvailableCodices } = await import('./api');
		expect(await listAvailableCodices()).toEqual([]);
	});

	it('installs the listed versions, naming the listed digests the realm pins', async () => {
		registry.listRegistryExtensions.mockClear();
		registry.getReleaseListText.mockResolvedValue(JSON.stringify(LIST));
		useOps({
			...extensionsMissing(['public_dashboard']),
			setup_state: pinned([D('1'), D('2'), D('3'), D('4')]),
			codex_install: () => ({ ok: true }),
			setup_step: () => ({ ok: true }),
			governance_update: () => ({ ok: true }),
			setup_launch: () => ({ ok: true, status: 'alpha' })
		});
		const { saveSetupDraft, startSetupLaunch, fetchSetupLaunchStatus } = await import('./api');
		await saveSetupDraft({ codex: { package: 'syntropia', version: '1.2.0' }, token: 'AAA' });
		await startSetupLaunch();
		await vi.waitFor(async () => expect((await fetchSetupLaunchStatus()).status).toBe('completed'));
		const installs = run.mock.calls.filter(([name]) => name === 'extension_install').map(([, args]) => args);
		expect(installs).toEqual([
			{ extension: 'public_dashboard', version: '1.3.11', checksum: D('2') },
			{ extension: 'zone_selector', version: '1.4.0', checksum: D('4') }
		]);
		expect(registry.listRegistryExtensions).not.toHaveBeenCalled(); // not the registry's newest
		expect(run.mock.calls.find(([name]) => name === 'codex_install')?.[1]).toEqual({
			codex: 'syntropia',
			version: '1.2.0',
			checksum: D('1')
		});
	});

	it('installs nothing of a list changed after the installer pinned it', async () => {
		registry.getReleaseListText.mockResolvedValue(JSON.stringify(LIST));
		useOps({
			...extensionsMissing(['public_dashboard']),
			setup_state: pinned([D('1'), D('3'), D('4')]), // public_dashboard's listed digest is not pinned
			setup_step: () => ({ ok: true })
		});
		const { saveSetupDraft, startSetupLaunch, fetchSetupLaunchStatus } = await import('./api');
		await saveSetupDraft({ codex: { package: 'syntropia', version: '1.2.0' }, token: 'AAA' });
		await startSetupLaunch();
		await vi.waitFor(async () => expect((await fetchSetupLaunchStatus()).status).toBe('failed'));
		const failed = (await fetchSetupLaunchStatus()).steps.find((s) => s.status === 'failed');
		expect(failed?.error).toMatch(/which this realm does not pin; the list changed after the installer checked it/);
		expect(run.mock.calls.some(([name]) => name === 'extension_install' || name === 'codex_install')).toBe(false);
	});

	it('stops where the realm pins digests and its list is gone, since it was set up from one', async () => {
		useOps({ setup_state: pinned([D('1')]) });
		const { realmReleaseList } = await import('./api');
		await expect(realmReleaseList()).rejects.toThrow(
			'The list of release 0.8.4, which this realm was set up from, is not in its file registry'
		);
	});

	it('passes a failed read on, never taking it for "no list"', async () => {
		useOps({ setup_state: () => ({ ok: false, error: 'the realm is out of cycles' }) });
		const { realmReleaseList } = await import('./api');
		await expect(realmReleaseList()).rejects.toThrow('the realm is out of cycles');
		useOps({ status: () => ({ ok: false, error: 'status is unavailable' }) });
		await expect(realmReleaseList()).rejects.toThrow('status is unavailable');
		expect(registry.getReleaseListText).not.toHaveBeenCalled();
	});

	it('stops on a status without a version', async () => {
		useOps({ status: () => ({ ok: true }) });
		const { realmReleaseList } = await import('./api');
		await expect(realmReleaseList()).rejects.toThrow("The realm's status names no version");
	});

	it('works as before where the registry holds no list', async () => {
		registry.listRegistryCodices.mockResolvedValue([
			{ codex_id: 'syntropia', versions: ['1.1.0', '1.2.0'], latest: '1.2.0' },
			{ codex_id: 'dominion', versions: ['1.0.1'], latest: '1.0.1' }
		]);
		registry.getExtensionManifest.mockResolvedValue({ name: 'x' });
		const { listAvailableCodices } = await import('./api');
		expect((await listAvailableCodices()).map((c) => c.id)).toEqual(['syntropia', 'dominion']);
	});
});
