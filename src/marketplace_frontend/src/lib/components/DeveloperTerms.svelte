<script lang="ts">
  import { onMount } from 'svelte';
  import { _ } from 'svelte-i18n';
  import Spinner from '$lib/components/Spinner.svelte';
  import { principalStore } from '$lib/auth';
  import { marketplace } from '$lib/canisters';
  import { acceptedBefore, readLegalText, rememberAccepted, type LegalText } from '$lib/legal-text';

  /** Whether the signed-in person accepts the current Developer Terms; also when there are none to accept. The slot shows
   *  until they do. */
  export let accepted = false;

  let terms: LegalText | null = null;
  let failed = false;
  $: principal = $principalStore?.toText() ?? '';
  $: recall(terms, principal);
  $: box = terms?.blocks.flatMap((block) => (block.kind === 'box' ? block.runs : [])) ?? [];

  function recall(current: LegalText | null, account: string) {
    accepted = current !== null && acceptedBefore(current, account);
  }

  function choose(event: Event & { currentTarget: HTMLInputElement }) {
    accepted = event.currentTarget.checked;
    if (terms) rememberAccepted(terms, principal, accepted);
  }

  async function read() {
    failed = false;
    terms = null;
    try {
      terms = await readLegalText('developer', marketplace.get_legal_text);
    } catch (error) {
      console.warn('[legal] developer not read:', error);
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
{:else if !terms}
  <Spinner />
{:else if box.length}
  <label lang="en">
    <input type="checkbox" checked={accepted} on:change={choose} />
    <span>{#each box as run}{#if run.href}<a href={run.href} target="_blank" rel="noreferrer" class:bold={run.bold}>{run.text}</a>{:else}<span class:bold={run.bold}>{run.text}</span>{/if}{/each}</span>
  </label>
  {#if !accepted}<slot />{/if}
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
