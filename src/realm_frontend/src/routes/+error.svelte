<script lang="ts">
	import '../app.pcss';
	import { page } from '$app/stores';
	import { _ } from 'svelte-i18n';
	import NotFound from './utils/pages/NotFound.svelte';
	import Maintenance from './utils/pages/Maintenance.svelte';
	import ServerError from './utils/pages/ServerError.svelte';

	const pages = {
		400: Maintenance,
		404: NotFound,
		500: ServerError
	} as const;

	type ErrorCode = keyof typeof pages;

	const status = +$page.status;
	const index = Object.keys(pages)
		.map((x) => +x)
		.reduce((p, c) => (p < status ? c : p)) as ErrorCode;
	const component = pages[index];
	const errMessage = $page.error?.message;

	import MetaTag from './utils/MetaTag.svelte';

	const path: string = `/errors/${index}`;
	const description: string = `${index} - Smart Social Contracts`;
	const title: string = `Realms - ${index} page`;
</script>

<MetaTag {path} {description} {title} />

{#if index === 500}
	<ServerError
		description={errMessage || $_('errors.server_error_description')}
		btnTitle={errMessage ? $_('errors.refresh_page') : $_('errors.go_back_home')}
		reloadOnClick={!!errMessage}
	/>
{:else}
	<svelte:component this={component} />
{/if}
