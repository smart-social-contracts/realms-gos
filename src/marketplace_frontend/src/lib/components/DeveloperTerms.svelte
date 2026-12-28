<script lang="ts">
  import { onMount } from 'svelte';
  import { _ } from 'svelte-i18n';
  import { acceptedBefore, readLegalText, rememberAccepted, type LegalText } from '$lib/legal-text';

  /** Whether the visitor accepts the current Developer Terms; also when there are none to accept. */
  export let accepted = false;

  let terms: LegalText | null = null;
  let failed = false;
  $: box = terms?.blocks.flatMap((block) => (block.kind === 'box' ? block.runs : [])) ?? [];

  async function read() {
    failed = false;
    try {
      terms = await readLegalText('developer');
      accepted = acceptedBefore(terms);
    } catch (error) {
      console.warn('[legal] developer not read from the registry:', error);
      accepted = false;
      failed = true;
    }
  }

  onMount(read);
</script>

{#if failed}
  <p class="failed" role="alert">
    {$_('developer.terms_failed')}
    <button type="button" on:click={read}>{$_('upload.retry')}</button>
  </p>
{:else if terms && box.length}
  <label lang="en">
    <input type="checkbox" bind:checked={accepted} on:change={() => terms && rememberAccepted(terms, accepted)} />
    <span>{#each box as run}{#if run.href}<a href={run.href} target="_blank" rel="noreferrer" class:bold={run.bold}>{run.text}</a>{:else}<span class:bold={run.bold}>{run.text}</span>{/if}{/each}</span>
  </label>
{/if}

<style>
  label { display: flex; gap: 0.6rem; align-items: flex-start; margin: 1rem 0; line-height: 1.5; cursor: pointer; }
  input { margin: 0.25rem 0 0; flex: none; }
  a { color: var(--accent); }
  .bold { font-weight: 600; }
  .failed { margin: 1rem 0; color: var(--danger); }
  button {
    margin-left: 0.5rem; padding: 0.3rem 0.6rem; border: 1px solid var(--border); border-radius: 0.4rem;
    background: var(--surface); color: var(--text-muted);
  }
</style>
