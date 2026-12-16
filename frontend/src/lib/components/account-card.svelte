<script lang="ts">
	import HistoryIcon from '@lucide/svelte/icons/history';
	import PauseIcon from '@lucide/svelte/icons/pause';
	import PencilIcon from '@lucide/svelte/icons/pencil';
	import PlayIcon from '@lucide/svelte/icons/play';
	import TriangleAlertIcon from '@lucide/svelte/icons/triangle-alert';
	import ConnectorIcon from '$lib/components/connector-icon.svelte';
	import { Button } from '$lib/components/ui/button';
	import * as Card from '$lib/components/ui/card';
	import { Checkbox } from '$lib/components/ui/checkbox';
	import { Input } from '$lib/components/ui/input';
	import { Label } from '$lib/components/ui/label';
	import { capabilityLabel, connectorFor, sortPermissions } from '$lib/config';
	import { editableLogin, request, savePermissions, type Connection } from '$lib/connections';

	/** One connected account: its status, actions and permissions. */
	let {
		conn,
		showServer = false,
		highlighted = false,
		onchange,
		onremove,
		onedit
	}: {
		conn: Connection;
		/** Also show where the mailbox lives (when another account has its address). */
		showServer?: boolean;
		highlighted?: boolean;
		onchange: (conn: Connection) => void;
		onremove: (id: number) => void;
		onedit: (conn: Connection) => void;
	} = $props();

	let connector = $derived(connectorFor(conn.service_type));
	let renaming = $state(false);
	let renameValue = $state('');

	/** Human label for `status`. 'needs_reauth' is set when the provider
	 * refused the saved login, often during an AI call. */
	let statusLabel = $derived(
		conn.status === 'needs_reauth'
			? editableLogin.has(conn.service_type)
				? 'login refused'
				: 'needs reconnecting'
			: conn.status === 'disabled'
				? 'paused'
				: conn.status
	);

	/** Why an account stopped working, and what to do about it. */
	let refusedMessage = $derived(
		conn.service_type === 'odoo'
			? "Odoo refused this account's saved API key, so your agent can't use it. Keys often expire (Odoo preselects 1 day). Create a new key in Odoo, then click Update login."
			: conn.service_type === 'imap'
				? "The mail server refused this account's saved password, so your agent can't use it. If you changed the password or app password, click Update login."
				: "The provider no longer accepts this account's saved login (access was removed, or it expired). Your agent can't use it until you reconnect it."
	);

	async function update(change: Promise<Connection>, fallback: string) {
		try {
			onchange(await change);
		} catch (err) {
			alert(err instanceof Error ? err.message : fallback);
		}
	}

	/** Pause keeps the login and permissions but stops the agent using the account. */
	function setPaused(paused: boolean) {
		update(
			request(`/api/connections/${conn.id}`, 'PATCH', { status: paused ? 'disabled' : 'active' }),
			'Could not change the account'
		);
	}

	function togglePermission(capability: string, allowed: boolean) {
		// Shown at once; put back by the reply if the save fails.
		const before = conn;
		onchange({
			...conn,
			permissions: conn.permissions.map((p) => (p.capability === capability ? { ...p, allowed } : p))
		});
		savePermissions(conn.id, { [capability]: allowed })
			.then(onchange)
			.catch(() => onchange(before));
	}

	function startRename() {
		renameValue = conn.display_name;
		renaming = true;
	}

	function saveRename() {
		const name = renameValue.trim();
		renaming = false;
		if (!name || name === conn.display_name) return;
		update(request(`/api/connections/${conn.id}`, 'PATCH', { display_name: name }), 'Could not rename');
	}

	async function disconnect() {
		if (!confirm(`Disconnect "${conn.display_name}"? Your AI agent will lose access immediately.`)) {
			return;
		}
		const res = await fetch(`/api/connections/${conn.id}`, { method: 'DELETE' });
		if (res.ok) onremove(conn.id);
	}
</script>

<Card.Root class="transition-shadow duration-500 {highlighted ? 'ring-2 ring-primary' : ''}">
	<Card.Content class="flex flex-col gap-4">
		<!-- Phones: the account on top, its buttons in a grid below. -->
		<div class="flex flex-col gap-3 sm:flex-row sm:items-center">
			<div class="flex min-w-0 flex-1 items-center gap-3">
			{#if connector}
				<ConnectorIcon {connector} />
			{/if}
			<div class="min-w-0 flex-1">
				{#if renaming}
					<!-- svelte-ignore a11y_autofocus -->
					<Input
						type="text"
						class="h-7 w-full max-w-xs"
						autofocus
						bind:value={renameValue}
						onblur={saveRename}
						onkeydown={(e) => e.key === 'Enter' && saveRename()}
					/>
				{:else}
					<button class="truncate font-medium hover:underline" onclick={startRename} title="Rename">
						{conn.display_name}
					</button>
				{/if}
				{#if conn.identity && conn.identity !== conn.display_name}
					<p class="truncate text-sm" title={conn.identity}>
						{conn.identity}
						{#if showServer && conn.server}
							<span class="text-muted-foreground">· {conn.server}</span>
						{/if}
					</p>
				{:else if showServer && conn.server}
					<p class="truncate text-sm text-muted-foreground">{conn.server}</p>
				{/if}
				<p class="flex items-center gap-1 text-sm">
					{#if conn.status === 'needs_reauth'}
						<span
							class="inline-flex items-center gap-1 rounded-md bg-amber-500/15 px-1.5 py-0.5 text-xs font-medium text-amber-700 dark:text-amber-400"
						>
							<TriangleAlertIcon class="size-3.5" />
							{statusLabel}
						</span>
					{:else}
						<span
							class={conn.status === 'active'
								? 'text-green-600 dark:text-green-400'
								: 'text-muted-foreground'}
						>
							{statusLabel}
						</span>
					{/if}
				</p>
			</div>
			</div>
			{#if conn.status === 'needs_reauth' && connector?.oauthStart}
				<!-- A plain link: OAuth needs a full-page visit to the provider. -->
				<Button
					size="sm"
					class="w-full sm:w-auto"
					href={`${connector.oauthStart}?account=${conn.id}`}
					data-sveltekit-reload
				>
					Reconnect
				</Button>
			{:else if conn.status === 'needs_reauth' && editableLogin.has(conn.service_type)}
				<Button size="sm" class="w-full sm:w-auto" onclick={() => onedit(conn)}>Update login</Button>
			{/if}
			<div class="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-center">
				<Button variant="outline" size="sm" class="sm:border-transparent sm:bg-transparent sm:shadow-none" href={`/dashboard/activity?account=${conn.id}`}>
					<HistoryIcon />
					Activity
				</Button>
				{#if conn.status === 'active'}
					<Button variant="outline" size="sm" onclick={() => setPaused(true)}>
						<PauseIcon />
						Pause
					</Button>
				{:else if conn.status === 'disabled'}
					<Button variant="outline" size="sm" onclick={() => setPaused(false)}>
						<PlayIcon />
						Resume
					</Button>
				{/if}
				<Button variant="outline" size="sm" onclick={() => onedit(conn)}>
					<PencilIcon />
					Edit
				</Button>
				<Button variant="destructive" size="sm" onclick={disconnect}>Disconnect</Button>
			</div>
		</div>

		<div class="border-t border-border pt-4">
			<p class="mb-2 text-xs font-medium tracking-wide text-muted-foreground uppercase">
				What your agent may do
			</p>
			<div class="grid grid-cols-1 gap-y-2.5 min-[400px]:grid-cols-2 sm:flex sm:flex-wrap sm:gap-x-5 sm:gap-y-2">
				{#each sortPermissions(conn.permissions) as perm (perm.capability)}
					<Label class="text-sm font-normal">
						<Checkbox
							checked={perm.allowed}
							onCheckedChange={(checked) => togglePermission(perm.capability, checked === true)}
						/>
						{capabilityLabel(perm.capability)}
					</Label>
				{/each}
			</div>
			{#if conn.status === 'needs_reauth'}
				<p
					class="mt-3 flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-sm text-amber-700 dark:text-amber-400"
				>
					<TriangleAlertIcon class="mt-0.5 size-4 shrink-0" />
					<span>{refusedMessage}</span>
				</p>
			{:else if conn.status === 'disabled'}
				<p class="mt-3 rounded-lg border border-border bg-muted/50 px-3 py-2 text-sm text-muted-foreground">
					Paused: your agent can't use this account until you resume it. Its login and permissions
					are kept.
				</p>
			{:else if !conn.permissions.some((p) => p.allowed)}
				<p
					class="mt-3 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-sm text-amber-700 dark:text-amber-400"
				>
					Nothing allowed yet: your agent can see this account but can't do anything with it. Tick
					what it may do above.
				</p>
			{/if}
		</div>
	</Card.Content>
</Card.Root>
