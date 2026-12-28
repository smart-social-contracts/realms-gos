<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/stores';
	import { Button, Heading, P, Spinner } from 'flowbite-svelte';
	import { _ } from 'svelte-i18n';
	import { backendReady } from '$lib/canisters';
	import { must, quarter } from '$lib/realm';
	import { testMoneyPayment } from '$lib/setup/sharedTokens';
	import { realmName } from '$lib/stores/realmInfo';
	import { pageTitle } from '$lib/utils/page-title';

	let loading = $state(true);
	let error = $state('');
	let invoice = $state<Record<string, any> | undefined>();
	const payment = $derived(invoice && testMoneyPayment(invoice as Parameters<typeof testMoneyPayment>[0]));

	onMount(async () => {
		try {
			await backendReady;
			const { invoices } = await must(quarter.read('my_invoices', { count: 100 }));
			const id = $page.url.searchParams.get('invoice');
			invoice = invoices.find((row: { id: string }) => row.id === id);
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			loading = false;
		}
	});
</script>

<svelte:head>
	<title>{pageTitle($_('pay.title'), $realmName)}</title>
</svelte:head>

<div class="mt-4 max-w-xl space-y-4 px-4 md:px-6">
	<Heading tag="h1" class="text-2xl">{$_('pay.title')}</Heading>
	{#if loading}
		<Spinner />
	{:else if error}
		<p class="text-red-600" role="alert">{error}</p>
	{:else if invoice && payment}
		<P weight="semibold">{$_('pay.what', { values: { amount: payment.amount, reason: invoice.reason?.replace('TaxDeclaration:', '') || invoice.id } })}</P>
		<P>{$_('pay.how', { values: { symbol: invoice.symbol } })}</P>
		<Button href={payment.link} target="_blank" rel="noopener noreferrer">{$_('pay.open')}</Button>
	{:else}
		<P>{$_('pay.none')}</P>
	{/if}
	<p><a class="text-sm text-primary-600 hover:underline" href="/extensions/member_dashboard">{$_('pay.back')}</a></p>
</div>
