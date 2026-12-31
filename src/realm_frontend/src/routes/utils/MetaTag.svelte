<script lang="ts">
	import { page } from '$app/stores';
	import { MetaTags } from 'svelte-meta-tags';
	import { SITE_NAME } from '$lib/globals';
	import { realmName } from '$lib/stores/realmInfo';
	import { pageTitle } from '$lib/utils/page-title';
	export let path: string = '';
	export let description: string = '';
	export let title: string = '';
</script>

<MetaTags
	title={pageTitle(title, $realmName)}
	{description}
	openGraph={{
		type: 'website',
		url: `${$page.url.origin}${path}`,
		title: `${title}`,
		description: `${description}`,
		siteName: SITE_NAME + ''
	}}
	twitter={{
		cardType: 'summary',
		title: `${title}`,
		description: `${description}`
	}}
/>
