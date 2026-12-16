<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import ChevronRightIcon from '@lucide/svelte/icons/chevron-right';
	import PlusIcon from '@lucide/svelte/icons/plus';
	import TriangleAlertIcon from '@lucide/svelte/icons/triangle-alert';
	import ConnectDialog from '$lib/components/connect-dialog.svelte';
	import ConnectorIcon from '$lib/components/connector-icon.svelte';
	import { Badge } from '$lib/components/ui/badge';
	import { serviceCategories, type Connector } from '$lib/config';
	import { loadConnections, type Connection } from '$lib/connections';

	let connections = $state<Connection[]>([]);
	let loadError = $state('');

	/** The connector whose dialog is open (first account, straight from the catalogue). */
	let connecting = $state<Connector | null>(null);
	let connectOpen = $state(false);

	onMount(async () => {
		// Links from before connector pages existed: ?gmail_... now belongs on the Gmail page.
		if (/[?&]gmail_/.test(window.location.search)) {
			goto(`/dashboard/connectors/gmail${window.location.search}`, { replaceState: true });
			return;
		}
		try {
			connections = await loadConnections();
		} catch (e) {
			loadError = e instanceof Error ? e.message : 'Something went wrong';
		}
	});

	function accountsOf(connector: Connector) {
		return connections.filter((c) => c.service_type === connector.id);
	}

	/** The first account is added from here; later ones on the connector's page. */
	function connect(connector: Connector) {
		if (connector.oauthStart) {
			// OAuth connectors have no form: the provider's own sign-in page asks.
			window.location.href = connector.oauthStart;
			return;
		}
		connecting = connector;
		connectOpen = true;
	}

	/** After connecting (and choosing permissions), show the new account on its connector's page. */
	function onsaved(conn: Connection) {
		connections = connections.some((c) => c.id === conn.id)
			? connections.map((c) => (c.id === conn.id ? conn : c))
			: [...connections, conn];
	}

	let wasOpen = false;
	$effect(() => {
		if (wasOpen && !connectOpen && connecting && accountsOf(connecting).length > 0) {
			goto(`/dashboard/connectors/${connecting.id}`);
		}
		wasOpen = connectOpen;
	});
</script>

<svelte:head>
	<title>Connectors</title>
</svelte:head>

<div>
	<h1 class="text-2xl font-semibold">Connectors</h1>
	<p class="mt-2 text-sm text-muted-foreground">
		Connect your accounts and choose what your agent may do with each. They all work through your
		one MCP endpoint (top right).
	</p>

	{#if loadError}
		<p class="mt-6 text-sm text-destructive">{loadError}</p>
	{/if}

	{#each serviceCategories as category (category.id)}
		<section class="mt-10">
			<div class="mb-1 flex items-baseline gap-3">
				<h2 class="text-base font-semibold">{category.label}</h2>
				<span class="text-sm text-muted-foreground">{category.description}</span>
			</div>

			<div class="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 2xl:grid-cols-5">
				{#each category.connectors as connector (connector.id)}
					{@const accounts = accountsOf(connector)}
					{@const needsAttention = accounts.filter((c) => c.status === 'needs_reauth').length}
					{#if connector.availability === 'available'}
						<!-- The whole card opens the connector's page; Connect sits above that link. -->
						<div
							class="group relative flex flex-col gap-3 rounded-xl bg-card p-5 ring-1 ring-foreground/10 transition-all focus-within:ring-2 focus-within:ring-ring hover:ring-2 hover:ring-primary/40"
						>
							<div class="flex items-start justify-between gap-2">
								<ConnectorIcon {connector} />
								{#if needsAttention > 0}
									<Badge
										variant="outline"
										class="gap-1 border-amber-500/40 text-amber-700 dark:text-amber-400"
									>
										<TriangleAlertIcon class="size-3" />
										{needsAttention} to fix
									</Badge>
								{:else if accounts.length > 0}
									<Badge variant="secondary">
										{accounts.length === 1 ? '1 account' : `${accounts.length} accounts`}
									</Badge>
								{/if}
							</div>
							<div>
								<a
									href={`/dashboard/connectors/${connector.id}`}
									class="font-medium outline-none after:absolute after:inset-0 after:rounded-xl"
								>
									{connector.label}
								</a>
								<p class="mt-1 text-sm text-muted-foreground">{connector.description}</p>
							</div>
							{#if accounts.length === 0}
								<button
									class="relative z-10 inline-flex w-fit items-center gap-1 text-sm font-medium text-primary hover:underline"
									onclick={() => connect(connector)}
								>
									<PlusIcon class="size-4" />
									Connect
								</button>
							{:else}
								<span class="inline-flex items-center gap-1 text-sm font-medium text-primary">
									Manage
									<ChevronRightIcon class="size-4 transition-transform group-hover:translate-x-0.5" />
								</span>
							{/if}
						</div>
					{:else}
						<div
							class="flex flex-col gap-3 rounded-xl border border-dashed border-border bg-card/40 p-5"
						>
							<div class="flex items-start justify-between gap-2">
								<ConnectorIcon {connector} class="opacity-60" />
								<Badge variant="outline">Coming soon</Badge>
							</div>
							<div>
								<p class="font-medium text-muted-foreground">{connector.label}</p>
								<p class="mt-1 text-sm text-muted-foreground">{connector.description}</p>
							</div>
						</div>
					{/if}
				{/each}
			</div>
		</section>
	{/each}
</div>

{#if connecting}
	<ConnectDialog connector={connecting} bind:open={connectOpen} {connections} {onsaved} />
{/if}
