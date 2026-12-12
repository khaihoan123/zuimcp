<script lang="ts">
	import EyeIcon from '@lucide/svelte/icons/eye';
	import EyeOffIcon from '@lucide/svelte/icons/eye-off';
	import type { HTMLInputAttributes } from 'svelte/elements';
	import { Input } from '$lib/components/ui/input';

	// A password field with a show/hide button. Showing what was typed is what
	// lets sign-up do without a "confirm password" field.
	let { value = $bindable(''), ...rest }: Omit<HTMLInputAttributes, 'type' | 'files'> = $props();
	let visible = $state(false);
</script>

<div class="relative">
	<Input type={visible ? 'text' : 'password'} bind:value class="pr-9" {...rest} />
	<button
		type="button"
		class="absolute inset-y-0 right-0 flex w-9 items-center justify-center text-muted-foreground transition-colors hover:text-foreground"
		aria-label={visible ? 'Hide password' : 'Show password'}
		aria-pressed={visible}
		onclick={() => (visible = !visible)}
	>
		{#if visible}
			<EyeOffIcon class="size-4" />
		{:else}
			<EyeIcon class="size-4" />
		{/if}
	</button>
</div>
