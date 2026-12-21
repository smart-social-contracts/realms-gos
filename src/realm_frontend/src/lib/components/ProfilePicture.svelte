<script lang="ts">
	import type { Snippet } from 'svelte';
	import { untrack } from 'svelte';
	import { _ } from 'svelte-i18n';
	import { must, quarter } from '$lib/realm';
	import { avatarSource, fallbackAvatar } from '$lib/utils/avatar';
	import { pictureFromFile } from '$lib/utils/pictureFile';

	/**
	 * The member's own picture, which their card names in ``avatar``, with the controls to change or remove it unless
	 * ``editable`` is false. A new picture is shown as it will be kept before the member saves it with their own
	 * profile_update. ``children`` sits beside the picture.
	 */
	let {
		user,
		avatar,
		editable = true,
		children
	}: { user: string; avatar: string; editable?: boolean; children?: Snippet } = $props();

	let shown = $state('');
	let hasPicture = $state(false);
	let preview = $state('');
	let saving = $state(false);
	let error = $state('');
	let saved = $state(''); // 'saved' or 'removed' once the realm has confirmed it, for a headless browser to wait on
	let fileInput: HTMLInputElement | undefined = $state();
	let loads = 0;

	const readPicture = async (who: string) => (await must(quarter.read('user_picture', { user: who }))).value;

	$effect(() => {
		const [who, value] = [user, avatar];
		untrack(() => {
			const load = ++loads;
			hasPicture = Boolean(value);
			preview = '';
			void avatarSource(who, value, readPicture).then((src) => {
				if (load === loads) shown = src;
			});
		});
	});

	async function choose(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = ''; // so that choosing the same file again is noticed
		if (!file) return;
		error = '';
		saved = '';
		try {
			preview = await pictureFromFile(file);
		} catch (e) {
			console.error('Could not make a picture of the file:', e);
			error = $_('settings.picture_unreadable');
		}
	}

	/** Keep ``picture`` (a data URL) as the member's picture, or remove theirs (""). */
	async function save(picture: string) {
		saving = true;
		error = '';
		try {
			await must(quarter.run('profile_update', { avatar: picture }));
			loads++; // a load still under way shows the old picture
			shown = picture || fallbackAvatar(user);
			hasPicture = Boolean(picture);
			preview = '';
			saved = picture ? 'saved' : 'removed';
			window.dispatchEvent(new CustomEvent('profilePictureUpdated', { detail: { profilePictureUrl: picture } }));
		} catch (e) {
			console.error('Could not save the picture:', e);
			error = $_('settings.picture_save_failed');
		} finally {
			saving = false;
		}
	}

	const secondary =
		'px-3 py-1.5 text-sm font-medium text-gray-800 bg-white border border-gray-300 rounded-lg hover:bg-gray-100 disabled:opacity-50 disabled:cursor-not-allowed dark:bg-gray-600 dark:text-white dark:border-gray-500 dark:hover:bg-gray-500';
	const primary =
		'px-3 py-1.5 text-sm font-medium text-white bg-blue-600 rounded-lg hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed';
</script>

<div class="flex items-center gap-4">
	{#if preview || shown}
		<img
			src={preview || shown}
			alt={$_('settings.profile_picture')}
			class="w-16 h-16 flex-shrink-0 rounded-full object-cover border-2 border-gray-200 dark:border-gray-600"
		/>
	{:else}
		<div class="w-16 h-16 flex-shrink-0 rounded-full bg-gray-200 dark:bg-gray-700"></div>
	{/if}
	{@render children?.()}
</div>

{#if editable}
<div
	class="mt-3 flex flex-wrap items-center gap-2"
	data-avatar-state={saving ? 'saving' : preview ? 'preview' : saved}
>
	{#if preview}
		<button type="button" class={primary} onclick={() => save(preview)} disabled={saving} data-avatar-save>
			{saving ? $_('settings.picture_saving') : $_('settings.picture_save')}
		</button>
		<button type="button" class={secondary} onclick={() => (preview = '')} disabled={saving}>
			{$_('settings.picture_cancel')}
		</button>
		<span class="text-xs text-gray-500 dark:text-gray-400">{$_('settings.picture_preview_help')}</span>
	{:else}
		<button type="button" class={secondary} onclick={() => fileInput?.click()} disabled={saving}>
			{$_('settings.picture_change')}
		</button>
		{#if hasPicture}
			<button type="button" class={secondary} onclick={() => save('')} disabled={saving} data-avatar-remove>
				{saving ? $_('settings.picture_saving') : $_('settings.picture_remove')}
			</button>
		{/if}
	{/if}
	<input bind:this={fileInput} type="file" accept="image/*" class="hidden" onchange={choose} data-avatar-file />
</div>
{#if error}
	<p class="mt-2 text-sm text-red-600 dark:text-red-400">{error}</p>
{/if}
{/if}
