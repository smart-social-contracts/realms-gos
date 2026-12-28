<script lang="ts">
  import { onMount } from 'svelte';
  import { _ } from 'svelte-i18n';
  import { marketplaceEnvironment } from '$lib/environment-bar';
  import { portalPage, readLegalText, type Block, type LegalDoc } from '$lib/legal-text';

  /** Which text. It is in English only, whatever the page's language. */
  export let doc: LegalDoc;

  let blocks: Block[] | null = null;
  let failed = false;
  let portal = '';
  $: title = blocks?.[0]?.kind === 'title' ? blocks[0].text : doc === 'developer' ? 'Developer Terms' : $_(`environment_bar.${doc}`);

  onMount(async () => {
    portal = portalPage(marketplaceEnvironment(window.location.hostname), doc);
    try {
      ({ blocks } = await readLegalText(doc));
    } catch (error) {
      console.warn(`[legal] ${doc} not read from the registry:`, error);
      failed = true;
    }
  });
</script>

<svelte:head>
  <title>{title} · Realms GOS</title>
</svelte:head>

<article class="legal-page" lang="en" aria-busy={!blocks && !failed}>
  <h1>{title}</h1>
  {#if failed}
    <p role="alert">
      This text could not be loaded. Please reload the page{#if portal}, or <a href={portal}>read it on the portal</a>{/if}.
    </p>
  {:else if !blocks}
    <p role="status">Loading…</p>
  {:else}
    {#each blocks as block}
      {#if block.kind === 'heading'}
        <h2>{block.text}</h2>
      {:else if block.kind === 'text'}
        <p>{#each block.runs as run}{#if run.href}<a href={run.href} target="_blank" rel="noreferrer" class:bold={run.bold}>{run.text}</a>{:else}<span class:bold={run.bold}>{run.text}</span>{/if}{/each}</p>
      {/if}
    {:else}
      <p role="status">This text has not been published here yet.</p>
    {/each}
  {/if}
</article>

<style>
  .legal-page {
    max-width: 46rem;
    margin: 0 auto;
    padding: 2rem 1.25rem 4rem;
    line-height: 1.65;
    color: var(--text);
  }
  h1 { margin: 0 0 1.5rem; font-size: 2rem; }
  h2 { margin: 2rem 0 0.5rem; font-size: 1.2rem; }
  p { margin: 0 0 0.9rem; overflow-wrap: anywhere; }
  .bold { font-weight: 600; }
</style>
