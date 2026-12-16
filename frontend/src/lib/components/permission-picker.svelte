<script lang="ts">
	import { Button } from '$lib/components/ui/button';
	import { Checkbox } from '$lib/components/ui/checkbox';
	import { Label } from '$lib/components/ui/label';
	import { capabilityLabel, permissionPresets, sortPermissions } from '$lib/config';
	import type { Permission } from '$lib/connections';

	/** Choosing what the agent may do on a new account. Only edits the list;
	 * the parent saves it. */
	let { permissions = $bindable() }: { permissions: Permission[] } = $props();

	let presets = $derived(permissionPresets[permissions[0]?.capability.split('.')[0] ?? ''] ?? []);

	function matches(capabilities: string[]) {
		return permissions.every((p) => p.allowed === capabilities.includes(p.capability));
	}

	function apply(capabilities: string[]) {
		permissions = permissions.map((p) => ({ ...p, allowed: capabilities.includes(p.capability) }));
	}

	function toggle(capability: string, allowed: boolean) {
		permissions = permissions.map((p) => (p.capability === capability ? { ...p, allowed } : p));
	}
</script>

<div class="flex flex-col gap-4">
	{#if presets.length > 0}
		<div class="flex flex-wrap gap-2">
			{#each presets as preset (preset.label)}
				<Button
					type="button"
					size="sm"
					variant={matches(preset.capabilities) ? 'default' : 'outline'}
					aria-pressed={matches(preset.capabilities)}
					onclick={() => apply(preset.capabilities)}
				>
					{preset.label}
				</Button>
			{/each}
		</div>
	{/if}
	<div class="grid gap-2 sm:grid-cols-2">
		{#each sortPermissions(permissions) as perm (perm.capability)}
			<Label class="text-sm font-normal">
				<Checkbox
					checked={perm.allowed}
					onCheckedChange={(checked) => toggle(perm.capability, checked === true)}
				/>
				{capabilityLabel(perm.capability)}
			</Label>
		{/each}
	</div>
</div>
