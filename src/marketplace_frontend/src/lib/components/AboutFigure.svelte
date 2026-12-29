<script lang="ts">
/** One of the intro video's drawings. It plays from the moment it is seen; the slot holds its labels. */
import { onMount } from "svelte";

export let name: string;
export let alt: string;
export let width: number;
export let height: number;

let figure: HTMLElement;
let seen = false;

onMount(() => {
  const watch = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting) return;
    seen = true;
    watch.disconnect();
  }, { rootMargin: "-25% 0px" });
  watch.observe(figure);
  return () => watch.disconnect();
});
</script>

<figure bind:this={figure}>
  <div class="picture">
    <img src={seen ? `/images/${name}.svg` : undefined} {alt} {width} {height} class:seen />
  </div>
  <slot />
</figure>

<style>
  figure { position: relative; margin: 1.75rem auto; }
  .picture { overflow: hidden; }
  img { display: block; width: 100%; height: auto; visibility: hidden; }
  .seen { visibility: visible; }
</style>
