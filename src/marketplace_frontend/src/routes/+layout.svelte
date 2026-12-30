<script lang="ts">import { onMount } from "svelte";
import { browser } from "$app/environment";
import { goto } from "$app/navigation";
import { page } from "$app/stores";
import { _, locale } from "svelte-i18n";
import { initI18n, setLocale, supportedLocales } from "$lib/i18n";
import "../index.scss";
import { bootstrapAuth, isAuthenticated, login, logout, principalStore } from "$lib/auth";
import { invalidateActor, marketplace } from "$lib/canisters";
import { shortPrincipal } from "$lib/format";
import { ALPHA_RELEASE, CONFIG, TEST_MODE, TEST_MODE_II_BYPASS, resolveCasalsUrlLive } from "$lib/config";
import { CONTACT_EMAIL, CONTACT_MAILTO } from "$lib/contact";
import { environmentBar, marketplaceEnvironment, type Bar } from "$lib/environment-bar";
import EnvironmentBar from "$lib/components/EnvironmentBar.svelte";
import Spinner from "$lib/components/Spinner.svelte";

const accountHref = ALPHA_RELEASE ? "/developer" : "/my-purchases";
const accountLabel = ALPHA_RELEASE ? "nav.developer" : "nav.my_purchases";
let casalsUrl = "";
$: isHome = $page.url.pathname === "/";
$: isFlush = isHome || $page.url.pathname === "/about";
let booted = false;
let signingIn = false;
$: signInLabel = signingIn ? "nav.signing_in" : "nav.sign_in";
let isController = false;
let searchTerm = "";
let i18nReady = false;
let showLanguageMenu = false;
let heroScrolled = false;
let bar: Bar | null = null;
function submitSearch() {
  const q = searchTerm.trim();
  if (!q) return;
  goto(`/?q=${encodeURIComponent(q)}`);
}
function onWindowScroll() {
  heroScrolled = window.scrollY > 24;
}
onMount(async () => {
  if (!browser) return;
  bar = environmentBar(marketplaceEnvironment(window.location.hostname));
  await initI18n();
  i18nReady = true;
  await bootstrapAuth();
  booted = true;
  refreshController();
  onWindowScroll();
  try {
    casalsUrl = await resolveCasalsUrlLive();
  } catch {
    casalsUrl = "";
  }
});
$: if (browser && $locale) document.documentElement.lang = $locale;
async function refreshController() {
  try {
    const r = await marketplace.status();
    const status = r?.Ok ?? r;
    isController = Boolean(status?.is_caller_controller);
  } catch {
    isController = false;
  }
}
async function handleLogin() {
  // A second sign-in cancels the first, which still takes seconds once the Internet Identity window has closed.
  if (signingIn) return null;
  signingIn = true;
  try {
    const { principal } = await login();
    invalidateActor();
    refreshController();
    return principal;
  } finally {
    signingIn = false;
  }
}
async function handleLandingLogin() {
  if ((await handleLogin()) && isHome) await goto("/developer");
}
async function handleLogout() {
  await logout();
  invalidateActor();
  refreshController();
}
$: routeIsActive = (path) => {
  if (path === "/") return $page.url.pathname === "/";
  return $page.url.pathname.startsWith(path);
};
</script>

<svelte:window on:click={() => (showLanguageMenu = false)} on:scroll={onWindowScroll} />
<svelte:head>
  <title>Realms GOS - The Governance Operating System</title>
</svelte:head>

{#if browser && i18nReady}
{#if bar}
  <EnvironmentBar {bar} />
{/if}
{#if isHome}
  <div class="hero-chrome" class:hidden={heroScrolled}>
    <a class="hero-chrome-btn hero-chrome-about" href="/about">
      <span class="hero-chrome-label">{$_('landing.what_is_this')}</span>
    </a>
    {#if CONFIG.forum_url}
      <a class="hero-chrome-btn hero-chrome-forum" href={CONFIG.forum_url} title={$_('nav.forum')}>
        <svg class="nav-svg" viewBox="0 0 24 24" aria-hidden="true">
          <path d="M4 5h11v8H8l-4 3z" />
          <path d="M18 9h2v11l-4-3H9v-1" />
        </svg>
        <span class="hero-chrome-label">{$_('nav.forum')}</span>
      </a>
    {/if}
    {#if $isAuthenticated && $principalStore}
      <a class="hero-chrome-btn" href={accountHref} aria-label={$_(accountLabel)} title={$principalStore.toText()}>
        <span class="hero-chrome-label">{shortPrincipal($principalStore.toText())}</span>
      </a>
    {:else}
      <button class="hero-chrome-btn hero-chrome-icon" on:click={handleLandingLogin} aria-busy={signingIn} aria-label={$_(signInLabel)} title={$_(signInLabel)}>
        {#if signingIn}
          <span style="display: flex" aria-hidden="true"><Spinner size={18} /></span>
        {:else}
          <svg class="nav-svg" viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="12" cy="8" r="4" />
            <path d="M6 21v-2a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v2" />
          </svg>
        {/if}
      </button>
    {/if}
    <div class="lang" on:click|stopPropagation>
      <button
        class="hero-chrome-btn hero-chrome-icon"
        on:click={() => (showLanguageMenu = !showLanguageMenu)}
        aria-label={$_('lang.select')}
        title={$_('lang.select')}
        aria-expanded={showLanguageMenu}
      >
        <svg class="nav-svg" viewBox="0 0 24 24" aria-hidden="true">
          <circle cx="12" cy="12" r="9" />
          <path d="M3 12h18" />
          <path d="M12 3c2.6 3 3.9 6 3.9 9s-1.3 6-3.9 9c-2.6-3-3.9-6-3.9-9s1.3-6 3.9-9z" />
        </svg>
      </button>
      {#if showLanguageMenu}
        <ul class="lang-menu" role="menu">
          {#each supportedLocales as loc}
            <li>
              <button
                role="menuitemradio"
                aria-checked={$locale === loc.id}
                class:active={$locale === loc.id}
                on:click={() => { setLocale(loc.id); showLanguageMenu = false; }}
              >{loc.name}</button>
            </li>
          {/each}
        </ul>
      {/if}
    </div>
  </div>
{/if}
{#if TEST_MODE}
  <div class="test-mode-banner" role="alert">
    {TEST_MODE_II_BYPASS ? $_('test_mode.banner_signed_in') : $_('test_mode.banner')}
  </div>
{/if}
<header class="topbar" class:overlay={isHome} class:revealed={!isHome || heroScrolled}>
  <div class="bar">
    <div class="brand-group">
      <a href="/" class="brand" aria-label="Realms Marketplace home">
        <img src="/images/logo_sphere_only.svg" alt="" />
      </a>
    </div>

    <form class="search" on:submit|preventDefault={submitSearch} role="search">
      <input
        type="search"
        bind:value={searchTerm}
        placeholder={$_('nav.search_placeholder')}
        aria-label={$_('nav.search')}
      />
      <button type="submit" class="icon-btn" aria-label={$_('nav.search')} title={$_('nav.search')}>
        <svg class="nav-svg" viewBox="0 0 24 24" aria-hidden="true">
          <circle cx="11" cy="11" r="7" />
          <path d="M20 20l-3.5-3.5" />
        </svg>
      </button>
    </form>

    <nav class="actions" aria-label="Account and tools">
      {#if CONFIG.forum_url}
        <a class="icon-btn labelled" href={CONFIG.forum_url} title={$_('nav.forum')}>
          <svg class="nav-svg" viewBox="0 0 24 24" aria-hidden="true">
            <path d="M4 5h11v8H8l-4 3z" />
            <path d="M18 9h2v11l-4-3H9v-1" />
          </svg>
          <span>{$_('nav.forum')}</span>
        </a>
      {/if}

      {#if isController}
        <a class="icon-btn" href="/admin" class:active={routeIsActive('/admin')} aria-label={$_('nav.admin')} title={$_('nav.admin')}>
          <i class="ti ti-shield-lock" aria-hidden="true"></i>
        </a>
      {/if}

      <div class="lang" on:click|stopPropagation>
        <button
          class="icon-btn"
          on:click={() => (showLanguageMenu = !showLanguageMenu)}
          aria-label={$_('lang.select')}
          title={$_('lang.select')}
          aria-expanded={showLanguageMenu}
        >
          <svg class="nav-svg" viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="12" cy="12" r="9" />
            <path d="M3 12h18" />
            <path d="M12 3c2.6 3 3.9 6 3.9 9s-1.3 6-3.9 9c-2.6-3-3.9-6-3.9-9s1.3-6 3.9-9z" />
          </svg>
        </button>
        {#if showLanguageMenu}
          <ul class="lang-menu" role="menu">
            {#each supportedLocales as loc}
              <li>
                <button
                  role="menuitemradio"
                  aria-checked={$locale === loc.id}
                  class:active={$locale === loc.id}
                  on:click={() => { setLocale(loc.id); showLanguageMenu = false; }}
                >{loc.name}</button>
              </li>
            {/each}
          </ul>
        {/if}
      </div>

      <span class="divider" aria-hidden="true"></span>

      {#if !booted}
        <span class="muted">…</span>
      {:else if $isAuthenticated && $principalStore}
        <a class="who" href={accountHref} title={$principalStore.toText()}>
          <i class="ti ti-user" aria-hidden="true"></i>
          <span class="who-id">{shortPrincipal($principalStore.toText())}</span>
        </a>
        <button class="icon-btn" on:click={handleLogout} aria-label={$_('nav.sign_out')} title={$_('nav.sign_out')}>
          <i class="ti ti-logout" aria-hidden="true"></i>
        </button>
      {:else}
        <button class="icon-btn" on:click={handleLogin} aria-busy={signingIn} aria-label={$_(signInLabel)} title={$_(signInLabel)}>
          {#if signingIn}
            <span style="display: flex" aria-hidden="true"><Spinner size={18} /></span>
          {:else}
            <svg class="nav-svg" viewBox="0 0 24 24" aria-hidden="true">
              <circle cx="12" cy="8" r="4" />
              <path d="M6 21v-2a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v2" />
            </svg>
          {/if}
        </button>
      {/if}
    </nav>
  </div>
</header>

<main class="main" class:flush={isFlush}>
  <slot />
</main>

<footer class="footer">
  <div class="footer-card">
    <div class="socials">
      <a
        class="social"
        href="https://github.com/smart-social-contracts/realms-gos"
        target="_blank"
        rel="noreferrer"
        aria-label={$_('footer.github')}
        title={$_('footer.github')}
      >
        <i class="ti ti-brand-github" aria-hidden="true"></i>
      </a>
      {#if casalsUrl}
        <a
          class="social casals"
          href={casalsUrl}
          target="_blank"
          rel="noreferrer"
          aria-label={$_('footer.casals')}
          title={$_('footer.casals')}
        >
          <img src="/images/casals-logo.png" alt="" width="28" height="28" />
        </a>
      {/if}
      <a
        class="social mail"
        id="contact"
        href={CONTACT_MAILTO}
        aria-label="{$_('footer.contact')} {CONTACT_EMAIL}"
        title={CONTACT_EMAIL}
      >
        <i class="ti ti-mail" aria-hidden="true"></i>
      </a>
    </div>
    <div class="legal">
      <a href="/privacy">{$_('environment_bar.privacy')}</a>
      <span aria-hidden="true">·</span>
      <a href="/terms">{$_('environment_bar.terms')}</a>
    </div>
    <div class="build-line">{$_('footer.open_source')}</div>
    <div class="build-meta">{$_('footer.build', { values: { version: __BUILD_VERSION__, commit: __BUILD_COMMIT__ } })}</div>
    <a class="icp" href="https://internetcomputer.org" target="_blank" rel="noreferrer">
      <img src="/images/internet-computer-icp-logo.svg" alt="Internet Computer Logo" width="24" height="24" />
      <span>{$_('footer.built_on_ic')}</span>
    </a>
  </div>
</footer>
{:else}
<div class="loading-screen"><div class="spinner"></div></div>
{/if}

<style>
  .test-mode-banner {
    position: sticky;
    top: 0;
    z-index: 1000;
    padding: 0.45rem 1rem;
    background: #b00020;
    color: #fff;
    font-weight: 600;
    text-align: center;
  }
  .topbar {
    position: sticky;
    top: var(--environment-bar-height, 0px);
    z-index: 30;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
  }
  .topbar.overlay {
    position: fixed;
    left: 0;
    right: 0;
    top: var(--environment-bar-height, 0px);
    overflow: hidden;
    transition: transform 0.25s ease, opacity 0.2s ease, visibility 0.2s;
  }
  .topbar.overlay:not(.revealed) {
    transform: translateY(-110%);
    opacity: 0;
    visibility: hidden;
    pointer-events: none;
  }
  .topbar.overlay.revealed {
    transform: none;
    opacity: 1;
    visibility: visible;
    pointer-events: auto;
  }
  .hero-chrome {
    position: fixed;
    z-index: 40;
    box-sizing: border-box;
    top: calc(var(--environment-bar-height, 0px) + max(0.5rem, env(safe-area-inset-top, 0px)));
    left: 0;
    width: 100%;
    max-width: 100vw;
    max-width: 100svw;
    padding: 0 0.65rem;
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    grid-auto-flow: column;
    grid-auto-columns: auto;
    align-items: center;
    column-gap: 0.4rem;
    pointer-events: none;
    transition: opacity 0.2s ease, visibility 0.2s;
    text-size-adjust: 100%;
    -webkit-text-size-adjust: 100%;
  }
  .hero-chrome > * { pointer-events: auto; min-width: 0; }
  .hero-chrome-about { justify-self: start; max-width: 100%; }
  .hero-chrome-label { overflow: hidden; text-overflow: ellipsis; }
  .hero-chrome .lang { justify-self: end; }
  .hero-chrome-btn.hero-chrome-icon {
    width: 2.25rem;
    padding: 0;
    flex: none;
  }
  .nav-svg {
    width: 1.1rem;
    height: 1.1rem;
    display: block;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.75;
    stroke-linecap: round;
    stroke-linejoin: round;
  }
  .hero-chrome.hidden {
    opacity: 0;
    visibility: hidden;
    pointer-events: none;
  }
  .hero-chrome-btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 0.4rem;
    height: 2.4rem;
    padding: 0 0.95rem;
    border: 1px solid var(--border-strong);
    border-radius: 999px;
    background: #ffffff;
    color: var(--text);
    font-size: 0.875rem;
    font-weight: 600;
    text-decoration: none;
    white-space: nowrap;
    cursor: pointer;
    box-shadow: 0 1px 2px #0000000a;
    transition: background 0.15s ease, border-color 0.15s ease;
  }
  .hero-chrome-btn:hover { background: var(--surface); border-color: var(--border-strong); }
  .bar {
    display: flex;
    align-items: center;
    gap: 1.25rem;
    max-width: 1200px;
    margin: 0 auto;
    padding: 0 1.5rem;
    height: 60px;
  }
  .brand-group {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    flex-shrink: 0;
  }
  .brand {
    display: inline-flex;
    align-items: center;
    flex-shrink: 0;
    text-decoration: none;
  }
  .brand img {
    height: 36px;
    width: auto;
    display: block;
  }
  .search {
    flex: 1;
    display: flex;
    gap: 0.4rem;
    max-width: 520px;
    margin: 0 auto;
  }
  .search input {
    flex: 1;
    min-width: 0;
    padding: 0.5rem 0.8rem;
    border: 1px solid var(--border);
    border-radius: 0.5rem;
    background: var(--surface-2);
    font-size: 0.9rem;
    color: var(--text);
  }
  .search input:focus {
    outline: none;
    border-color: var(--border-strong);
    background: var(--surface);
  }
  .actions {
    display: flex;
    align-items: center;
    gap: 0.35rem;
    flex-shrink: 0;
  }
  .icon-btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 38px;
    height: 38px;
    border: 1px solid transparent;
    background: none;
    color: var(--text-muted);
    border-radius: 0.5rem;
    text-decoration: none;
    cursor: pointer;
    transition: all 0.15s ease;
  }
  .icon-btn .ti { font-size: 1.25rem; line-height: 1; }
  .icon-btn.labelled span { display: none; }
  @media (min-width: 641px) {
    .icon-btn.labelled {
      width: auto;
      gap: 0.4rem;
      padding: 0 0.7rem;
      color: var(--text);
      font-size: 0.875rem;
      font-weight: 600;
    }
    .icon-btn.labelled span { display: inline; }
  }
  .icon-btn:hover { background: var(--surface-2); color: var(--text); }
  .icon-btn.active { background: var(--surface-3); color: var(--text); }
  .search .icon-btn { border-color: var(--border); }
  .divider {
    width: 1px;
    height: 24px;
    background: var(--border);
    margin: 0 0.25rem;
  }
  .who {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    font-size: 0.85rem;
    color: var(--text-muted);
    white-space: nowrap;
    text-decoration: none;
    padding: 0.35rem 0.5rem;
    border-radius: 0.5rem;
    transition: all 0.12s ease;
  }
  .who:hover { background: var(--surface-2); color: var(--text); }
  .who .ti { font-size: 1.1rem; }
  .who-id { font-family: 'SF Mono', 'Fira Code', monospace; }
  .muted { color: var(--text-faint); }

  .lang { position: relative; display: inline-flex; }
  .lang-menu {
    position: absolute;
    top: calc(100% + 6px);
    right: 0;
    min-width: 160px;
    margin: 0;
    padding: 0.35rem;
    list-style: none;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 0.6rem;
    box-shadow: 0 10px 30px -12px rgba(0, 0, 0, 0.25);
    z-index: 60;
  }
  .lang-menu li { margin: 0; }
  .lang-menu button {
    display: block;
    width: 100%;
    text-align: left;
    padding: 0.5rem 0.7rem;
    border: none;
    background: none;
    border-radius: 0.4rem;
    color: var(--text-muted);
    font-size: 0.875rem;
    cursor: pointer;
    transition: all 0.12s ease;
  }
  .lang-menu button:hover { background: var(--surface-2); color: var(--text); }
  .lang-menu button.active { color: var(--text); font-weight: 600; background: var(--surface-3); }

  .loading-screen {
    display: flex;
    align-items: center;
    justify-content: center;
    min-height: 100vh;
  }
  .spinner {
    width: 32px;
    height: 32px;
    border: 3px solid var(--surface-2);
    border-top-color: var(--primary);
    border-radius: 50%;
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin { to { transform: rotate(360deg); } }
  .main {
    max-width: 1200px;
    margin: 0 auto;
    padding: 2rem 1.5rem 4rem;
  }
  .main.flush {
    max-width: none;
    padding: 0 0 4rem;
  }

  /* Footer: centered links and build line, no card chrome. */
  .footer {
    padding: 0 1.5rem 2rem;
  }
  .footer-card {
    max-width: 1200px;
    margin: 0 auto;
    padding: 1.25rem 0 0.5rem;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 0.75rem;
  }
  .footer-card .socials {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 0.75rem;
  }
  .footer-card .social {
    color: var(--text-muted);
    text-decoration: none;
    transition: color 0.15s ease;
  }
  .footer-card .social:hover { color: var(--text); }
  .footer-card .social .ti { font-size: 1.4rem; }
  .footer-card .social.casals img {
    width: 28px;
    height: 28px;
    display: block;
    object-fit: contain;
  }
  .footer-card .social.mail .ti {
    font-size: 28px;
    line-height: 1;
  }
  .footer-card .legal {
    display: flex;
    gap: 0.4rem;
    font-size: 0.8rem;
    color: var(--text-muted);
  }
  .footer-card .legal a {
    color: var(--text-muted);
    text-decoration: none;
  }
  .footer-card .legal a:hover { color: var(--text); text-decoration: underline; }
  .footer-card .build-line {
    font-size: 0.75rem;
    color: var(--text-faint);
  }
  .footer-card .build-meta {
    font-size: 0.7rem;
    color: var(--text-faint);
    font-family: 'SF Mono', 'Fira Code', monospace;
  }
  .footer-card .icp {
    display: inline-flex;
    align-items: center;
    gap: 0.5rem;
    color: var(--text-muted);
    text-decoration: none;
    font-size: 0.875rem;
    transition: color 0.15s ease;
  }
  .footer-card .icp:hover { color: var(--text); }
  .footer-card .icp img { width: 24px; height: 24px; display: block; }

  @media (max-width: 760px) {
    .hero-chrome {
      top: calc(var(--environment-bar-height, 0px) + max(0.45rem, env(safe-area-inset-top, 0px)));
      padding: 0 0.55rem;
      column-gap: 0.3rem;
    }
    .hero-chrome-btn { height: 2rem; padding: 0 0.65rem; font-size: 0.75rem; }
    .hero-chrome-btn.hero-chrome-icon { width: 2rem; padding: 0; }
    .hero-chrome-forum .hero-chrome-label { display: none; }
    .bar {
      flex-wrap: nowrap;
      height: 52px;
      padding: 0 0.65rem;
      gap: 0.35rem;
    }
    .brand img { height: 28px; }
    .search { max-width: none; margin: 0; min-width: 0; gap: 0.25rem; }
    .search input { padding: 0.4rem 0.55rem; font-size: 0.8rem; }
    .icon-btn { width: 34px; height: 34px; }
    .divider, .who-id { display: none; }
  }
</style>
