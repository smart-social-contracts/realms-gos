<script>
	import { Button, Modal, Toggle, Alert } from 'flowbite-svelte';
	import { run, must } from '$lib/realm';
	import { realmInfo, testMode } from '$lib/stores/realmInfo';

	export let open = false;

	const FLAGS = [
		{ key: 'test_mode', store: 'testMode', label: 'Test mode', hint: 'Master switch — turning this off hides this editor and locks flags to admins' },
		{ key: 'ii_bypass', store: 'testModeIIBypass', label: 'II bypass', hint: 'Skip Internet Identity and show the deterministic test identity picker' },
		{ key: 'user_self_registration', store: 'testModeUserSelfRegistration', label: 'User self-registration', hint: 'Allow users to join without an invitation code' },
		{ key: 'demo_data', store: 'testModeDemoData', label: 'Demo data', hint: 'Auto-activate the demo data simulator' },
		{ key: 'skip_terms', store: 'testModeSkipTerms', label: 'Skip terms', hint: 'Skip what people accept before they join' },
		{ key: 'skip_passport_zkproof', store: 'testModeSkipPassportZkproof', label: 'Skip passport ZK-proof', hint: 'Bypass passport zero-knowledge verification' },
		{ key: 'disable_monetary_tokens', store: 'testModeDisableMonetaryTokens', label: 'Disable monetary tokens', hint: 'Gray out the catalog\'s monetary tokens. A custom ledger stays selectable. Does not strip an already-configured ledger.' }
	];

	// Only the test-only flags are saved; realm_configure stores them as test_mode_<key>.
	const TEST_ONLY_KEYS = [
		'ii_bypass',
		'user_self_registration',
		'demo_data',
		'skip_terms',
		'skip_passport_zkproof'
	];

	let values = {};
	let saving = false;
	let error = '';
	let message = '';

	// Snapshot current flags each time the modal opens
	$: if (open) syncFromStore();

	function syncFromStore() {
		const info = $realmInfo;
		const next = {};
		for (const f of FLAGS) next[f.key] = !!info[f.store];
		values = next;
		error = '';
		message = '';
	}

	function testOnlyFlags() {
		const flags = {};
		for (const key of TEST_ONLY_KEYS) flags[`test_mode_${key}`] = !!values[key];
		return flags;
	}

	async function save() {
		saving = true;
		error = '';
		message = '';
		try {
			const result = await must(
				run('realm_configure', { test_mode: !!values.test_mode, test_flags: testOnlyFlags() })
			);
			await realmInfo.fetch({ force: true });
			message = result.proposal
				? `Proposal ${result.proposal} filed: the flags change once it is accepted`
				: 'Test flags updated';
			if (!values.test_mode) open = false;
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			saving = false;
		}
	}
</script>

{#if $testMode}
	<Modal
		bind:open
		title="Test flags"
		size="md"
		autoclose={false}
		outsideclose
		class="max-h-[min(90dvh,40rem)] overflow-hidden flex flex-col"
		classBody="min-h-0 overflow-y-auto"
		classHeader="shrink-0"
		classFooter="shrink-0"
	>
		<p class="text-sm text-gray-500 dark:text-gray-400">
			Anyone can change these flags while test mode is on.
		</p>
		<Alert color="red" class="border border-red-300 py-2 text-sm">
			<span class="font-semibold">WARNING:</span> turning off "Test mode" hides this editor and
			locks further flag changes to canister admins.
		</Alert>
		<div class="space-y-2">
			{#each FLAGS as flag (flag.key)}
				<div
					class="flex items-center justify-between gap-3"
					title={flag.hint}
					aria-label="{flag.label}. {flag.hint}"
				>
					<p class="text-sm font-medium text-gray-900 dark:text-white">{flag.label}</p>
					<Toggle color="blue" bind:checked={values[flag.key]} disabled={saving} />
				</div>
			{/each}
		</div>
		{#if error}
			<Alert color="red" class="mt-2">{error}</Alert>
		{/if}
		{#if message}
			<Alert color="green" class="mt-2">{message}</Alert>
		{/if}
		<svelte:fragment slot="footer">
			<!-- Explicit colors: the flowbite primary palette maps to --color-primary-*
			     CSS vars that are unset on realms without branding. -->
			<Button
				color="none"
				class="bg-primary-600 text-white hover:bg-primary-700"
				on:click={save}
				disabled={saving}
			>
				{saving ? 'Saving…' : 'Save'}
			</Button>
			<Button color="alternative" on:click={() => (open = false)} disabled={saving}>Close</Button>
		</svelte:fragment>
	</Modal>
{/if}
