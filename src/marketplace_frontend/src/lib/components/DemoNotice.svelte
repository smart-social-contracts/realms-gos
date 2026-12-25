<script lang="ts">
  // The notice of the site's environment, on every page: the demo's (the CLFO requires it there), staging's one line,
  // or a warning where the environment is unknown. One button hides all of it, but only until the tab is closed: it is
  // back on the next visit, so it never disappears for good.
  import { _ } from 'svelte-i18n';
  import { PRIVACY_URL, REPORT_URL, TERMS_URL, hideForSession, readHiddenForSession } from '$lib/demo-notice';

  export let kind: 'demo' | 'staging' | 'unknown' = 'demo';

  // The layout mounts the notice in the browser only, so this is read before the first paint: no flash on reload.
  let hidden = readHiddenForSession(() => sessionStorage);

  function hide() {
    hidden = true;
    hideForSession(() => sessionStorage);
  }
</script>

{#if !hidden}
  <aside class="demo-notice" aria-labelledby="demo-notice-title">
    <div class="inner">
      <p class="text">
        {#if kind === 'demo'}
          <strong id="demo-notice-title">{$_('demo_notice.title')}</strong>
          <span class="body">{$_('demo_notice.body')}</span>
        {:else}
          <strong id="demo-notice-title">{$_(`environment_notice.${kind}`)}</strong>
        {/if}
      </p>
      {#if kind === 'demo'}
        <p class="links">
          <a href={PRIVACY_URL} target="_blank" rel="noreferrer">{$_('demo_notice.privacy')}</a>
          <span aria-hidden="true">·</span>
          <a href={TERMS_URL} target="_blank" rel="noreferrer">{$_('demo_notice.terms')}</a>
          <span aria-hidden="true">·</span>
          <a href={REPORT_URL}>{$_('demo_notice.report')}</a>
        </p>
      {/if}
      <button type="button" class="hide" title={$_('demo_notice.hide_hint')} on:click={hide}>
        {$_('demo_notice.hide')}
      </button>
    </div>
  </aside>
{/if}

<style>
  /* Sticky at the end of the page: always on screen, and it never covers the footer. */
  .demo-notice {
    position: sticky;
    bottom: 0;
    z-index: 45;
    background: var(--primary);
    color: #ffffff;
    font-size: 0.85rem;
    line-height: 1.45;
  }
  .inner {
    max-width: 1200px;
    margin: 0 auto;
    padding: 0.75rem 1.5rem;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.4rem 1rem;
  }
  .text {
    flex: 1 1 32rem;
    margin: 0;
  }
  .links {
    margin: 0;
    display: inline-flex;
    gap: 0.4rem;
    white-space: nowrap;
  }
  .links a {
    color: #ffffff;
    text-decoration: underline;
    text-underline-offset: 2px;
  }
  .hide {
    margin-left: auto;
    padding: 0.25rem 0.7rem;
    border: 1px solid #ffffff80;
    border-radius: 999px;
    background: none;
    color: #ffffff;
    font-size: 0.8rem;
    white-space: nowrap;
  }
  .hide:hover {
    background: #ffffff1a;
  }
  @media (max-width: 760px) {
    .demo-notice {
      font-size: 0.8rem;
    }
    .inner {
      padding: 0.6rem 1rem;
    }
  }
</style>
