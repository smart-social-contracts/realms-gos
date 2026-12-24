<script lang="ts">import { _ } from "svelte-i18n";
import VerifiedBadge from "./VerifiedBadge.svelte";
import LikeButton from "./LikeButton.svelte";
import ItemIcon from "./ItemIcon.svelte";
import { categories, developerLabel, formatCount, formatPrice, looksLikePrincipal } from "$lib/format";
export let kind;
export let id;
export let name;
export let description;
export let version;
export let developer;
export let developerName = "";
export let icon = "";
export let priceE8s = 0;
export let installs = 0;
export let likes = 0;
export let categoriesStr = "";
export let verificationStatus = "unverified";
export let liked = false;
export let href;
export let thumbnail = "";
</script>

<!-- Top to bottom: the logo, name and price; the picture, if the listing has one; the description; the
     verified badge and the tags beside the like button. The footer sits at the bottom, so a row of cards lines up. -->
<a class="card" {href}>
  <div class="row top">
    <div class="icon"><ItemIcon {icon} {kind} /></div>
    <div class="title-block">
      <div class="title-line">
        <h3>{name}</h3>
      </div>
      <p class="meta">
        <span>v{version}</span>
        <span class="dot">·</span>
        <span class="dev" class:mono={!developerName && looksLikePrincipal(developer)}>{$_('card.by')} {developerLabel(developer, developerName)}</span>
        {#if installs > 0}
          <span class="dot">·</span>
          <span title={$_('card.installs_note')}>{$_('card.installs', { values: { count: formatCount(installs) } })}</span>
        {/if}
      </p>
    </div>
    <div class="price-badge">{priceE8s ? formatPrice(priceE8s) : $_('card.free')}</div>
  </div>

  {#if thumbnail}
    <img class="thumbnail" src={thumbnail} alt={name} loading="lazy" />
  {/if}

  <p class="description">{description}</p>

  <div class="row footer">
    <div class="tags">
      <VerifiedBadge status={verificationStatus} />
      {#each categories(categoriesStr) as c}
        <span class="cat">{c.replace(/_/g, ' ')}</span>
      {/each}
    </div>
    <LikeButton {kind} itemId={id} {liked} count={likes} />
  </div>
</a>

<style>
  .card {
    display: flex;
    flex-direction: column;
    gap: 0.85rem;
    text-decoration: none;
    color: inherit;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 0.85rem;
    padding: 1.1rem 1.2rem;
    transition: all 0.15s ease;
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.04);
  }
  .thumbnail {
    width: 100%;
    aspect-ratio: 16 / 9;
    object-fit: cover;
    object-position: top left;
    border-radius: 0.55rem;
    border: 1px solid var(--surface-2);
    display: block;
  }
  .card:hover {
    border-color: var(--border-strong);
    transform: translateY(-1px);
    box-shadow: 0 8px 22px -10px rgba(0, 0, 0, 0.18);
  }
  .row { display: flex; align-items: center; gap: 0.75rem; }
  .row.top { align-items: flex-start; }
  .icon {
    width: 44px; height: 44px;
    border-radius: 0.6rem;
    background: var(--surface-2);
    display: flex; align-items: center; justify-content: center;
    font-size: 1.4rem; flex-shrink: 0;
    color: var(--text);
  }
  .icon .ti { font-size: 1.5rem; line-height: 1; }
  .title-block { flex: 1; min-width: 0; }
  .title-line { display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap; }
  h3 { margin: 0; font-size: 1rem; font-weight: 600; color: var(--text); }
  .meta {
    margin: 3px 0 0; font-size: 0.75rem; color: var(--text-faint);
    display: flex; align-items: center; gap: 0.35rem; flex-wrap: wrap;
  }
  .meta .dot { color: var(--border-strong); }
  .meta .dev.mono { font-family: 'SF Mono', 'Fira Code', 'Consolas', monospace; }
  .price-badge {
    background: var(--surface-2); color: var(--text-muted);
    padding: 0.3rem 0.6rem; border-radius: 999px; font-size: 0.75rem; font-weight: 600;
    flex-shrink: 0; align-self: center;
  }
  .description {
    margin: 0; font-size: 0.85rem; color: var(--text-muted); line-height: 1.55;
    display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2;
    -webkit-box-orient: vertical; overflow: hidden;
  }
  .cat {
    background: var(--surface-2); color: var(--text-muted);
    padding: 0.15rem 0.55rem; border-radius: 0.35rem;
    font-size: 0.7rem; text-transform: capitalize;
  }
  .footer {
    justify-content: space-between; align-items: center; margin-top: auto;
    padding-top: 0.6rem; border-top: 1px solid var(--surface-2);
  }
  .tags { display: flex; flex-wrap: wrap; align-items: center; gap: 0.35rem; min-width: 0; }
</style>
