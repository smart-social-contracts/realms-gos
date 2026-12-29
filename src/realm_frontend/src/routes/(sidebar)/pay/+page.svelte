<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/stores';
	import { Button, Heading, P, Spinner } from 'flowbite-svelte';
	import { _ } from 'svelte-i18n';
	// @ts-ignore auth.js has no type declarations
	import { settleAuthSession } from '$lib/auth';
	import { signInStepHref } from '$lib/homeQuarter';
	import { must, quarter } from '$lib/realm';
	import { testMoneyPayment } from '$lib/setup/sharedTokens';
	// @ts-ignore stores/auth.js has no type declarations
	import { isAuthenticated } from '$lib/stores/auth';
	import { realmName } from '$lib/stores/realmInfo';
	import { pageTitle } from '$lib/utils/page-title';

	let settled = $state(false);
	let loaded = $state(false);
	let error = $state('');
	let invoice = $state<Record<string, any> | undefined>();
	const payment = $derived(invoice && testMoneyPayment(invoice as Parameters<typeof testMoneyPayment>[0]));

	onMount(() => {
		void settleAuthSession()
			.catch(report)
			.finally(() => (settled = true));
	});

	function report(e: unknown) {
		error = e instanceof Error ? e.message : String(e);
	}

	// Also when the visitor signs in while the page is open, as in the portal.
	$effect(() => {
		if (!settled || !$isAuthenticated) return;
		let current = true;
		find(() => current).catch((e) => current && report(e));
		return () => (current = false);
	});

	async function find(isCurrent: () => boolean) {
		const id = $page.url.searchParams.get('invoice');
		[error, loaded, invoice] = ['', false, undefined];
		await settleAuthSession();
		let from: unknown;
		do {
			const reply = await must(quarter.read('my_invoices', { count: 100, ...(from ? { from } : {}) }));
			if (!isCurrent()) return;
			invoice = reply.invoices.find((row: { id: string }) => row.id === id);
			from = reply.next;
		} while (!invoice && from);
		loaded = true;
	}
</script>

<svelte:head>
	<title>{pageTitle($_('pay.title'), $realmName)}</title>
</svelte:head>

<div class="mt-4 max-w-xl space-y-4 px-4 md:px-6">
	<Heading tag="h1" class="text-2xl">{$_('pay.title')}</Heading>
	{#if error}
		<p class="text-red-600" role="alert">{error}</p>
	{:else if settled && !$isAuthenticated}
		<P>{$_('pay.signed_out')}</P>
		<Button href={signInStepHref(`/pay${$page.url.search}`)}>{$_('common.sign_in')}</Button>
	{:else if !loaded}
		<Spinner />
	{:else if invoice && ['paid', 'cancelled'].includes(invoice.status)}
		<P>{$_('pay.closed')}</P>
	{:else if invoice && payment}
		<P weight="semibold">{$_('pay.what', { values: { amount: payment.amount, reason: invoice.reason?.replace('TaxDeclaration:', '') || invoice.id } })}</P>
		<P>{$_('pay.how', { values: { symbol: invoice.symbol } })}</P>
		<Button href={payment.link} target="_blank" rel="noopener noreferrer">{$_('pay.open')}</Button>
	{:else}
		<P>{$_('pay.none')}</P>
	{/if}
	<p><a class="text-sm text-primary-600 hover:underline" href="/extensions/member_dashboard">{$_('pay.back')}</a></p>
</div>
