<script lang="ts">
import { _, json } from "svelte-i18n";
import AboutFigure from "$lib/components/AboutFigure.svelte";
import CapitolBackdrop from "$lib/components/CapitolBackdrop.svelte";
import { CONTACT_MAILTO } from "$lib/contact";

const DEMO_URL = "https://demo.gos.earth";
const INVITE_URL = "https://va87xmcmgum.infomaniak.site";
const CODE_URL = "https://github.com/smart-social-contracts/realms-gos";
const STANDARD_URL = "https://github.com/smart-social-contracts/ggg";
const DOCS_URL = `${CODE_URL}/tree/main/docs`;

const VIDEOS = [
  { url: "https://youtu.be/BvizDBM0YgM", key: "intro", length: "9:28" },
  { url: "https://youtu.be/UyoItP863SY", key: "demo", length: "17:57" },
];
const STATUS = ["now", "later"];

type Label = { name: string; note: string };
type Part = { letter: string; role: string; paper: string; hacked: string };

$: items = (key: string) => ($json(`about.status.${key}.items`) ?? []) as string[];
$: labels = (key: string) => ($json(`about.${key}`) ?? []) as Label[];
$: parts = ($json("about.hack.rows") ?? []) as Part[];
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
      <p class="pitch">{$_("about.hero.what")}</p>
      <p class="pitch">{$_("about.hero.why")}</p>
      <p class="pitch strong">{$_("about.hero.realms")}</p>
      <p class="actions">
        <a class="button" href={DEMO_URL} target="_blank" rel="noreferrer">{$_("about.hero.tryDemo")}</a>
        <a class="button plain" href={VIDEOS[0].url} target="_blank" rel="noreferrer">{$_("about.hero.watchIntro")}</a>
      </p>
      <p class="note">{$_("about.hero.demoNote")}</p>
      <p class="note">{$_("about.hero.alphaBadge")} · <a href="/terms">{$_("environment_bar.terms")}</a></p>
    </div>
  </header>

  <div class="about-body">
    <section class="block" aria-labelledby="world-title">
      <h2 id="world-title">{$_("about.world.title")}</h2>
      <p>{$_("about.world.design")}</p>
      <p>{$_("about.world.capture")}</p>
      <div class="wide world">
        <AboutFigure name="world-hacked" alt={$_("about.world.alt")} width={1120} height={576}>
          <ul class="labels">
            {#each labels("world.layers") as { name, note }, i}
              <li class="layer l{i}"><strong>{name}</strong><span>{note}</span></li>
            {/each}
            {#each labels("world.callouts") as { name, note }, i}
              <li class="callout c{i}" class:red={i === 0}><strong>{name}</strong><span>{note}</span></li>
            {/each}
          </ul>
        </AboutFigure>
      </div>
      <p>{$_("about.world.sides")}</p>
    </section>

    <section class="block" aria-labelledby="hack-title">
      <h2 id="hack-title">{$_("about.hack.title")}</h2>
      <p>{$_("about.hack.intro")}</p>
      <div class="action">
        <AboutFigure name="action-hacked" alt={$_("about.hack.alt")} width={560} height={410}>
          <p class="cost red">{$_("about.hack.cost")} <span class="bar"></span> <strong>{$_("about.hack.low")}</strong></p>
        </AboutFigure>
      </div>
      <table>
        <thead>
          <tr><th scope="col">{$_("about.hack.action")}</th><th scope="col">{$_("about.hack.paper")}</th><th scope="col" class="red">{$_("about.hack.hacked")}</th></tr>
        </thead>
        <tbody>
          {#each parts as { letter, role, paper, hacked }}
            <tr><th scope="row"><b>{letter}</b> {role}</th><td>{paper}</td><td class="red">{hacked}</td></tr>
          {/each}
        </tbody>
      </table>
      <p>{$_("about.hack.defection")}</p>
    </section>

    <section class="block" aria-labelledby="ai-title">
      <h2 id="ai-title">{$_("about.ai.title")}</h2>
      <p>{$_("about.ai.text")}</p>
      <blockquote>{$_("about.ai.quote")}</blockquote>
      <p>{$_("about.ai.commitment")}</p>
      <p><a href={$_("about.mission.learnMoreUrl")} target="_blank" rel="noreferrer">{$_("about.mission.learnMore")}</a></p>
    </section>

    <section class="block" aria-labelledby="gos-title">
      <h2 id="gos-title">{$_("about.gos.title")}</h2>
      <p>{$_("about.gos.text")}</p>
      <div class="action">
        <AboutFigure name="action-gos" alt={$_("about.gos.alt")} width={560} height={384}>
          <p class="cost teal">{$_("about.hack.cost")} <span class="bar"></span> <strong>{$_("about.gos.high")}</strong></p>
        </AboutFigure>
      </div>
      <p>{$_("about.gos.effect")}</p>
      <p>{$_("about.gos.limit")}</p>
    </section>

    <section class="block" aria-labelledby="scale-title">
      <h2 id="scale-title">{$_("about.scale.title")}</h2>
      <p>{$_("about.scale.text")}</p>
      <div class="wide world">
        <AboutFigure name="world-gos" alt={$_("about.scale.alt")} width={1120} height={576}>
          <ul class="labels">
            {#each labels("world.layers") as { name, note }, i}
              <li class="layer l{i}"><strong>{name}</strong><span>{note}</span></li>
            {/each}
            {#each labels("scale.callouts") as { name, note }, i}
              <li class="callout l{i}" class:teal={i === 2}><strong>{name}</strong><span>{note}</span></li>
            {/each}
          </ul>
        </AboutFigure>
      </div>
      <p>{$_("about.scale.effect")}</p>
    </section>

    <section class="block" aria-labelledby="realms-title">
      <h2 id="realms-title">{$_("about.realms.title")}</h2>
      <p>{$_("about.realms.text")}</p>
      <figure class="wide">
        <a href="/images/demo-globe.webp" target="_blank" rel="noreferrer"><img src="/images/demo-globe.webp" alt={$_("about.realms.globe")} width="1600" height="796" loading="lazy" /></a>
        <figcaption>{$_("about.realms.globe")}</figcaption>
      </figure>
      <div class="columns">
        {#each ["codex", "budget"] as key}
          <figure>
            <a href="/images/demo-{key}.webp" target="_blank" rel="noreferrer"><img src="/images/demo-{key}.webp" alt={$_(`about.realms.${key}`)} width="1085" height="553" loading="lazy" /></a>
            <figcaption>{$_(`about.realms.${key}`)}</figcaption>
          </figure>
        {/each}
      </div>
      <p class="note">{$_("about.realms.simulated")}</p>
      <div class="columns points">
        <div>
          <h3>{$_("about.realms.legislation")}</h3>
          <p>{$_("about.realms.legislationText")}</p>
        </div>
        <div>
          <h3>{$_("about.realms.network")}</h3>
          <p>{$_("about.realms.networkText")}</p>
        </div>
        <div>
          <h3>{$_("about.realms.standard")}</h3>
          <p>{$_("about.realms.standardText")}</p>
          <p><a href={STANDARD_URL} target="_blank" rel="noreferrer">{$_("about.realms.standardLink")}</a></p>
        </div>
        <div>
          <h3>{$_("about.openSource.title")}</h3>
          <p>{$_("about.openSource.description")}</p>
          <p><a href={CODE_URL} target="_blank" rel="noreferrer">{$_("about.openSource.link")}</a></p>
        </div>
      </div>
      <h3>{$_("about.marketplace.title")}</h3>
      <p>{$_("about.marketplace.description")} <a href="/extensions">{$_("about.marketplace.link")}</a></p>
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

    <section class="block" id="getstarted" aria-labelledby="started-title">
      <h2 id="started-title">{$_("about.getStarted.title")}</h2>
      <p class="lede">{$_("about.hero.demoNote")}</p>
      <p class="actions">
        <a class="button" href={DEMO_URL} target="_blank" rel="noreferrer">{$_("about.hero.tryDemo")}</a>
        <a class="button plain" href={INVITE_URL} target="_blank" rel="noreferrer">{$_("about.hero.requestInvite")}</a>
        <a class="button plain" href={CONTACT_MAILTO}>{$_("about.getStarted.contact.button")}</a>
        <a class="button plain" href={DOCS_URL} target="_blank" rel="noreferrer">{$_("about.getStarted.developers.button")}</a>
      </p>
      <p><a href={CONTACT_MAILTO}>{$_("about.getStarted.pilot")}</a></p>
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
  .pitch { margin: 0 0 1rem; max-width: 40rem; font-size: 1.08rem; line-height: 1.6; }
  .strong { margin-bottom: 1.5rem; font-weight: 650; }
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
  h2 { margin: 0 0 0.9rem; font-size: clamp(1.5rem, 3.2vw, 2rem); line-height: 1.2; letter-spacing: -0.02em; text-wrap: balance; }
  h3 { margin: 0 0 0.35rem; font-size: 1.02rem; }
  .block p { margin: 0 0 0.6rem; color: var(--text-muted); }
  .block .lede { margin-bottom: 1.75rem; }
  .block p a:not(.button), .note a { color: var(--text); text-underline-offset: 0.18em; }
  .block > p { max-width: 42rem; }
  .wide { width: min(100vw - 3rem, 64rem); margin: 1.75rem 0 1.75rem 50%; transform: translateX(-50%); }
  .world :global(.picture) { mask-image: linear-gradient(90deg, transparent, #000 12%, #000 88%, transparent); }
  .action { max-width: 33rem; margin: 0 auto; }
  .red { --tone: #b94a48; }
  .teal { --tone: #2f5f5f; }
  .labels { margin: 0; padding: 0; list-style: none; font-size: 0.82rem; line-height: 1.35; }
  .labels li { position: absolute; width: 24%; margin: 0; transform: translateY(-50%); }
  .labels strong { display: block; color: var(--tone, var(--text)); font-size: 1rem; }
  .labels .layer { left: 74%; }
  .labels .callout { right: 75.5%; text-align: right; }
  .l0 { top: 15.6%; }
  .l1 { top: 34.7%; }
  .l2 { top: 53.8%; }
  .l3 { top: 85.4%; }
  .labels .l3 { width: auto; border-radius: 1rem; background: #fffffff0; box-shadow: 0 0 0.8rem 0.6rem #fffffff0; }
  .labels .c0 { top: 46.2%; right: 73%; }
  .labels .c1 { top: 60.4%; right: 73%; }
  .cost { display: flex; align-items: center; gap: 0.75rem; color: var(--text-muted); font-size: 0.95rem; }
  .cost strong { color: var(--tone); }
  .bar { flex: 1; height: 0.6rem; border-radius: 1rem; background: linear-gradient(90deg, var(--tone) var(--level), var(--surface-2) 0); }
  .cost.red { --level: 8%; }
  .cost.teal { --level: 96%; }
  table { width: 100%; margin: 0 0 1.25rem; border-collapse: collapse; font-size: 0.95rem; }
  th, td { padding: 0.65rem 1rem 0.65rem 0; border-bottom: 1px solid var(--border); color: var(--tone, var(--text-muted)); font-weight: 400; text-align: left; vertical-align: top; }
  thead th { font-weight: 650; }
  th b { display: block; color: var(--text); font-size: 1.2rem; }
  blockquote { max-width: 42rem; margin: 1.5rem 0; font-size: clamp(1.25rem, 3vw, 1.6rem); font-weight: 650; line-height: 1.35; letter-spacing: -0.01em; text-wrap: balance; }
  .block figure { margin: 0; }
  .block figure.wide { margin: 1.75rem 0 1.75rem 50%; }
  .points { margin: 1.75rem 0; }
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
    .world :global(img) { width: 190%; max-width: none; margin-left: -45%; }
    .labels { display: grid; grid-template-columns: 1fr 1fr; gap: 0.75rem 1.25rem; margin-top: 1rem; }
    .labels li { position: static; width: auto; transform: none; padding: 0; box-shadow: none; }
    .labels .callout { text-align: left; }
    th, td { padding-right: 0.6rem; font-size: 0.88rem; }
  }
</style>
