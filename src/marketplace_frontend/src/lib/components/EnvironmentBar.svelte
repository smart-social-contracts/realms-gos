<script lang="ts">
  // The bar at the top of every page, the same as the portal's (gos-as-a-service, EnvironmentBar.svelte): a word for
  // the environment, a message and, on the demo, the links it requires. Hide lasts until the tab is closed.
  import { _ } from 'svelte-i18n';
  import {
    PRIVACY_URL,
    REPORT_URL,
    TERMS_URL,
    hideForSession,
    readHiddenForSession,
    type Bar
  } from '$lib/environment-bar';

  export let bar: Bar;

  // The layout mounts the bar in the browser only, so this is read before the first paint: no flash on reload.
  let hidden = readHiddenForSession(() => sessionStorage);

  function hide() {
    hidden = true;
    hideForSession(() => sessionStorage);
  }

  /** The header and the page make room for the bar through this variable, which follows its height as it wraps. */
  function inset(node: HTMLElement) {
    const root = document.documentElement;
    const apply = () => root.style.setProperty('--environment-bar-height', `${node.getBoundingClientRect().height}px`);
    apply();
    const observer = new ResizeObserver(apply);
    observer.observe(node);
    return {
      destroy() {
        observer.disconnect();
        root.style.removeProperty('--environment-bar-height');
      }
    };
  }
</script>

{#if !hidden}
  <div class="environment-bar" data-bar={bar} use:inset role="region" aria-label={$_(`environment_bar.${bar}.label`)}>
    <p>
      <strong>{$_(`environment_bar.${bar}.label`)}</strong> ·
      {#if bar !== 'unknown'}<strong>{$_('environment_bar.caution')}</strong>{/if}
      {$_(`environment_bar.${bar}.message`)}&ensp;
      {#if bar === 'demo'}
        <a href={PRIVACY_URL} target="_blank" rel="noreferrer">{$_('environment_bar.privacy')}</a>
        <a href={TERMS_URL} target="_blank" rel="noreferrer">{$_('environment_bar.terms')}</a>
        <a href={REPORT_URL}>{$_('environment_bar.report')}</a>
      {/if}
    </p>
    <button type="button" title={$_('environment_bar.hide_hint')} on:click={hide}>{$_('environment_bar.hide')}</button>
  </div>
{/if}

<style>
  :global(body) { padding-top: var(--environment-bar-height, 0px); }
  .environment-bar {
    position: fixed;
    top: 0;
    left: 0;
    right: 0;
    z-index: 45;
    display: flex;
    align-items: center;
    gap: 0.75rem;
    background: #f3f4f6;
    color: #374151;
    border-bottom: 1px solid #d1d5db;
    padding: 0.25rem 1rem;
    font-size: 0.8125rem;
    line-height: 1.4;
  }
  p { margin: 0; flex: 1; min-width: 0; }
  strong { color: #111827; }
  a { color: inherit; text-decoration: underline; margin-right: 0.5rem; white-space: nowrap; }
  button {
    flex-shrink: 0;
    border: 1px solid #d1d5db;
    background: #fff;
    color: inherit;
    border-radius: 0.375rem;
    padding: 0.0625rem 0.5rem;
    font-size: 0.75rem;
    font-weight: 500;
  }
  button:hover { background: #e5e7eb; }
</style>
