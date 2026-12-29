<script lang="ts">
import { _, json } from "svelte-i18n";
import CapitolBackdrop from "$lib/components/CapitolBackdrop.svelte";
import { CONTACT_MAILTO } from "$lib/contact";

const DEMO_URL = "https://demo.gos.earth";
const INVITE_URL = "https://va87xmcmgum.infomaniak.site";
const CODE_URL = "https://github.com/smart-social-contracts/realms-gos";
const DOCS_URL = `${CODE_URL}/tree/main/docs`;

const VIDEOS = [
  { url: "https://youtu.be/BvizDBM0YgM", key: "intro", length: "9:28" },
  { url: "https://youtu.be/UyoItP863SY", key: "demo", length: "17:57" },
];
const PRINCIPLES = ["transparency", "efficiency", "diversity", "resilience"];
const STATUS = ["now", "later"];

$: items = (key: string) => ($json(`about.status.${key}.items`) ?? []) as string[];
</script>

<svelte:head>
  <title>About · Realms GOS</title>
</svelte:head>

<article class="about">
  <header class="about-hero">
    <div class="about-hero-bg" aria-hidden="true">
      <CapitolBackdrop />
      <div class="about-hero-wash"></div>
    </div>
    <div class="about-hero-inner">
      <h1>{$_("about.hero.heading")}</h1>
      <p class="pitch">{$_("about.hero.lede")}</p>
      <p class="actions">
        <a class="button" href={DEMO_URL} target="_blank" rel="noreferrer">{$_("about.hero.tryDemo")}</a>
        <a class="button plain" href={VIDEOS[0].url} target="_blank" rel="noreferrer">{$_("about.hero.watchIntro")}</a>
      </p>
      <p class="note">{$_("about.hero.demoNote")}</p>
      <p class="note">{$_("about.hero.alphaBadge")} · <a href="/terms">{$_("environment_bar.terms")}</a></p>
    </div>
  </header>

  <div class="about-body">
    <section class="block example" aria-labelledby="example-title">
      <div>
        <h2 id="example-title">{$_("about.example.title")}</h2>
        <p>{$_("about.example.text")}</p>
        <p><a href={$_("about.mission.learnMoreUrl")} target="_blank" rel="noreferrer">{$_("about.mission.learnMore")}</a></p>
      </div>
      <figure>
        <a href="/images/about-vote.png" target="_blank" rel="noreferrer">
          <img src="/images/about-vote.png" alt={$_("about.example.alt")} width="1500" height="874" />
        </a>
        <figcaption>{$_("about.example.caption")}</figcaption>
      </figure>
    </section>

    <section class="block" aria-labelledby="how-title">
      <h2 id="how-title">{$_("about.principles.title")}</h2>
      <p class="lede">{$_("about.principles.intro")}</p>
      <div class="columns">
        {#each PRINCIPLES as key}
          <div>
            <h3>{$_(`about.principles.${key}.title`)}</h3>
            <p>{$_(`about.principles.${key}.description`)}</p>
          </div>
        {/each}
        <div>
          <h3>{$_("about.openSource.title")}</h3>
          <p>{$_("about.openSource.description")}</p>
          <p><a href={CODE_URL} target="_blank" rel="noreferrer">{$_("about.openSource.link")}</a></p>
        </div>
        <div>
          <h3>{$_("about.marketplace.title")}</h3>
          <p>{$_("about.marketplace.description")}</p>
          <p><a href="/extensions">{$_("about.marketplace.link")}</a></p>
        </div>
      </div>
    </section>

    <section class="block" aria-labelledby="status-title">
      <h2 id="status-title">{$_("about.status.title")}</h2>
      <p class="lede">{$_("about.status.intro")}</p>
      <div class="columns">
        {#each STATUS as key}
          <div>
            <h3>{$_(`about.status.${key}.title`)}</h3>
            <ul>
              {#each items(key) as item}
                <li>{item}</li>
              {/each}
            </ul>
          </div>
        {/each}
      </div>
    </section>

    <section class="block" id="videos" aria-labelledby="videos-title">
      <h2 id="videos-title">{$_("about.videos.title")}</h2>
      <p class="lede">{$_("about.videos.note")}</p>
      <div class="columns">
        {#each VIDEOS as video}
          <a class="video" href={video.url} target="_blank" rel="noreferrer">
            <span class="shot">
              <img src="/images/video-{video.key}.jpg" alt="" width="800" height="450" loading="lazy" />
              <span class="length">{video.length}</span>
            </span>
            <strong>{$_(`about.videos.${video.key}.title`)}</strong>
            <span>{$_(`about.videos.${video.key}.description`)}</span>
          </a>
        {/each}
      </div>
    </section>

    <section class="block" aria-labelledby="audience-title">
      <h2 id="audience-title">{$_("about.audience.title")}</h2>
      <div class="columns">
        <div>
          <h3>{$_("about.audience.communities.title")}</h3>
          <p>{$_("about.audience.communities.description")}</p>
        </div>
        <div>
          <h3>{$_("about.audience.institutions.title")}</h3>
          <p>{$_("about.audience.institutions.description")}</p>
          <p><a href={CONTACT_MAILTO}>{$_("about.audience.institutions.contact")}</a></p>
        </div>
      </div>
    </section>

    <section class="block" id="getstarted" aria-labelledby="started-title">
      <h2 id="started-title">{$_("about.getStarted.title")}</h2>
      <p class="lede">{$_("about.hero.demoNote")}</p>
      <p class="actions">
        <a class="button" href={DEMO_URL} target="_blank" rel="noreferrer">{$_("about.hero.tryDemo")}</a>
        <a class="button plain" href={INVITE_URL} target="_blank" rel="noreferrer">{$_("about.hero.requestInvite")}</a>
        <a class="button plain" href={CONTACT_MAILTO}>{$_("about.getStarted.contact.button")}</a>
        <a class="button plain" href={DOCS_URL} target="_blank" rel="noreferrer">{$_("about.getStarted.developers.button")}</a>
      </p>
    </section>
  </div>
</article>

<style>
  .about { background: #ffffff; }
  .about-hero {
    position: relative;
    overflow: hidden;
    padding: 4.5rem 0 3.25rem;
  }
  .about-hero-bg { position: absolute; inset: 0; }
  .about-hero-wash {
    position: absolute;
    inset: 0;
    background: linear-gradient(90deg, #fff 30%, #ffffff80 75%);
  }
  .about-hero-inner,
  .about-body {
    position: relative;
    max-width: 52rem;
    margin: 0 auto;
    padding: 0 1.5rem;
  }
  h1 {
    margin: 0 0 0.9rem;
    max-width: 36rem;
    font-size: clamp(1.85rem, 4.2vw, 2.65rem);
    line-height: 1.15;
    letter-spacing: -0.02em;
    text-wrap: balance;
  }
  .pitch {
    margin: 0 0 1.5rem;
    max-width: 34rem;
    font-size: 1.15rem;
  }
  .note { margin: 0 0 0.3rem; color: var(--text-muted); font-size: 0.9rem; }
  .actions { display: flex; flex-wrap: wrap; gap: 0.75rem; margin: 0 0 1rem; }
  .button {
    padding: 0.6rem 1.15rem;
    border: 1px solid var(--primary);
    border-radius: 8px;
    background: var(--primary);
    color: #ffffff;
    font-weight: 600;
    text-decoration: none;
  }
  .button:hover { background: var(--primary-hover); }
  .button.plain { background: #ffffff; color: var(--text); border-color: var(--border-strong); }
  .button.plain:hover { background: var(--surface-2); }

  .block { padding: 2.75rem 0; border-top: 1px solid var(--border); }
  h2 { margin: 0 0 0.65rem; font-size: 1.35rem; letter-spacing: -0.02em; }
  h3 { margin: 0 0 0.35rem; font-size: 1.02rem; }
  .block p { margin: 0 0 0.6rem; color: var(--text-muted); }
  .block .lede { margin-bottom: 1.75rem; }
  .block p a:not(.button), .note a { color: var(--text); text-underline-offset: 0.18em; }
  .example > div { max-width: 42rem; }
  figure { margin: 1.5rem 0 0; }
  figure img, .shot img {
    display: block;
    width: 100%;
    height: auto;
    border: 1px solid var(--border);
    border-radius: 8px;
  }
  figcaption { margin-top: 0.6rem; color: var(--text-faint); font-size: 0.85rem; }
  .columns { display: grid; grid-template-columns: 1fr 1fr; gap: 1.75rem 2.25rem; }
  ul { margin: 0; padding-left: 1.1rem; color: var(--text-muted); }
  li { margin: 0.3rem 0; }
  .video { display: flex; flex-direction: column; gap: 0.3rem; color: var(--text-muted); text-decoration: none; }
  .video strong { color: var(--text); font-size: 1.02rem; }
  .video:hover strong { text-decoration: underline; text-underline-offset: 0.16em; }
  .shot { position: relative; margin-bottom: 0.45rem; }
  .length {
    position: absolute;
    right: 0.5rem;
    bottom: 0.5rem;
    padding: 0.1rem 0.4rem;
    border-radius: 4px;
    background: #000000cc;
    color: #ffffff;
    font-size: 0.78rem;
    font-weight: 600;
  }

  @media (max-width: 760px) {
    .about-hero { padding: 3rem 0 2.25rem; }
    .about-hero-wash { background: #ffffffd9; }
    .columns { grid-template-columns: 1fr; }
  }
</style>
