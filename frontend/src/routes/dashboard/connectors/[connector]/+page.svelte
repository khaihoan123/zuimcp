<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { replaceState } from '$app/navigation';
	import ArrowLeftIcon from '@lucide/svelte/icons/arrow-left';
	import CheckIcon from '@lucide/svelte/icons/check';
	import PlusIcon from '@lucide/svelte/icons/plus';
	import AccountCard from '$lib/components/account-card.svelte';
	import ConnectDialog from '$lib/components/connect-dialog.svelte';
	import ConnectorIcon from '$lib/components/connector-icon.svelte';
	import EditAccountDialog from '$lib/components/edit-account-dialog.svelte';
	import { Button } from '$lib/components/ui/button';
	import * as Card from '$lib/components/ui/card';
	import { loadConnections, type Connection } from '$lib/connections';

	let { data } = $props();
	let connector = $derived(data.connector);

	/** Every account (other connectors' too: an address may be shared across them). */
	let connections = $state<Connection[]>([]);
	let loading = $state(true);
	let loadError = $state('');
	let accounts = $derived(connections.filter((c) => c.service_type === connector.id));

	let connectOpen = $state(false);
	/** Opens the connect dialog on its permissions step, for an account added
	 * through the provider's sign-in page. */
	let grantFor = $state<Connection | null>(null);
	let editing = $state<Connection | null>(null);
	let editOpen = $state(false);

	let notice = $state('');
	let oauthError = $state('');
	let highlightedId = $state<number | null>(null);

	// Addresses connected more than once (on different servers, e.g. during a
	// move from cPanel to Google): those cards also show the server.
	let sharedAddresses = $derived.by(() => {
		const seen = new Set<string>();
		const shared = new Set<string>();
		for (const c of connections) {
			if (!c.server || !c.identity) continue;
			const key = c.identity.trim().toLowerCase();
			(seen.has(key) ? shared : seen).add(key);
		}
		return shared;
	});

	function upsert(conn: Connection) {
		connections = connections.some((c) => c.id === conn.id)
			? connections.map((c) => (c.id === conn.id ? conn : c))
			: [...connections, conn];
	}

	async function refresh() {
		try {
			connections = await loadConnections();
		} catch (e) {
			loadError = e instanceof Error ? e.message : 'Something went wrong';
		}
	}

	function addAccount() {
		if (connector.oauthStart) {
			// OAuth connectors have no form: the provider's own sign-in page asks.
			window.location.href = connector.oauthStart;
			return;
		}
		grantFor = null;
		connectOpen = true;
	}

	function edit(conn: Connection) {
		editing = conn;
		editOpen = true;
	}

	function nameOf(id: number | null): string {
		return connections.find((c) => c.id === id)?.display_name ?? 'this account';
	}

	function idParam(value: string | null): number | null {
		const id = Number(value);
		return value && Number.isInteger(id) ? id : null;
	}

	/** Error codes the Gmail sign-in comes back with (api/gmail_oauth.py). */
	const oauthErrors: Record<string, string> = {
		not_configured:
			"Gmail isn't set up on this server yet. The administrator needs to add a Google OAuth client (GMAIL_OAUTH_CLIENT_ID).",
		not_logged_in: 'Your session ended. Log in again, then connect the account again.',
		invalid_state: "That Google sign-in expired or didn't start in this browser. Please try again.",
		access_denied: "You cancelled on Google's screen, so nothing was connected.",
		missing_scope:
			"Google didn't give access to the mailbox. Try again and keep the Gmail permission ticked.",
		no_refresh_token: 'Google sign-in did not finish. Please try again.'
	};

	/** Errors that name an account. The URL only carries its id (never an
	 * address: URLs end up in server logs), so the name comes from the list. */
	function oauthErrorMessage(error: string, connectionId: number | null): string {
		const name = nameOf(connectionId);
		if (error === 'already_connected') return `This Gmail account is already connected as '${name}'.`;
		if (error === 'connected_with_google_imap') {
			return `This address is already connected with IMAP on Google's own server as '${name}', which is the same mailbox. To use Gmail instead, disconnect that IMAP account first. Gmail is recommended: no app password needed.`;
		}
		if (error === 'wrong_account') {
			return `You signed in to a different Google account than the one '${name}' uses. Click Reconnect again and choose that account.`;
		}
		return oauthErrors[error] ?? 'Google sign-in failed. Please try again.';
	}

	/** Reads and removes what the provider's sign-in sent back, so a reload
	 * doesn't repeat it. */
	function takeOAuthResult() {
		const url = new URL(window.location.href);
		const params = new URLSearchParams(url.searchParams);
		const keys = ['gmail_connected', 'gmail_error', 'reconnected', 'connection', 'same_address_as'];
		if (keys.some((k) => url.searchParams.has(k))) {
			keys.forEach((k) => url.searchParams.delete(k));
			replaceState(url, {});
		}
		return params;
	}

	function showOAuthResult(params: URLSearchParams) {
		const connected = idParam(params.get('gmail_connected'));
		const error = params.get('gmail_error');
		if (error) {
			oauthError = oauthErrorMessage(error, idParam(params.get('connection')));
			return;
		}
		const conn = connections.find((c) => c.id === connected);
		if (!conn) return;
		if (params.get('reconnected') === '1') {
			notice = `Reconnected ${conn.display_name}. It works again, with the same permissions as before.`;
			return;
		}
		// New account: ask what the agent may do, as after any connect.
		grantFor = {
			...conn,
			same_address_as: (params.get('same_address_as') ?? '')
				.split(',')
				.map(idParam)
				.filter((id): id is number => id !== null)
		};
		connectOpen = true;
	}

	onMount(async () => {
		const oauthResult = takeOAuthResult();
		await refresh();
		loading = false;
		showOAuthResult(oauthResult);

		// A link to one account (#account-<id>, e.g. from Activity): scroll to it and flash it.
		const id = Number(window.location.hash.match(/^#account-(\d+)$/)?.[1]);
		if (!id) return;
		highlightedId = id;
		await tick();
		document.getElementById(`account-${id}`)?.scrollIntoView({ block: 'center' });
		setTimeout(() => (highlightedId = null), 2500);
	});
</script>

<svelte:head>
	<title>{connector.label} · Connectors</title>
</svelte:head>

<div class="mx-auto max-w-4xl">
	<a
		href="/dashboard/connectors"
		class="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
	>
		<ArrowLeftIcon class="size-4" />
		Connectors
	</a>

	<!-- Phones: title row, then the description and a full-width button below it. -->
	<div class="mt-4 flex flex-col gap-4 sm:flex-row sm:items-start">
		<div class="flex min-w-0 flex-1 items-start gap-3 sm:gap-4">
			<ConnectorIcon {connector} class="size-10 sm:size-12 sm:[&_svg]:size-6" />
			<div class="min-w-0 flex-1">
				<h1 class="text-xl font-semibold sm:text-2xl">{connector.label}</h1>
				<p class="mt-1 text-sm text-muted-foreground">{connector.description}</p>
			</div>
		</div>
		{#if accounts.length > 0}
			<Button class="w-full sm:w-auto" onclick={addAccount}>
				<PlusIcon />
				Add account
			</Button>
		{/if}
	</div>

	{#if connector.setupHint}
		<p class="mt-4 rounded-lg border border-border bg-muted/40 px-4 py-3 text-sm text-muted-foreground">
			{connector.setupHint}
		</p>
	{/if}

	{#if notice}
		<p
			class="mt-6 flex items-center gap-2 rounded-lg border border-green-600/30 bg-green-600/10 px-4 py-3 text-sm"
		>
			<CheckIcon class="size-4 shrink-0 text-green-600 dark:text-green-400" />
			{notice}
		</p>
	{/if}
	{#if oauthError}
		<p
			class="mt-6 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive"
		>
			{oauthError}
		</p>
	{/if}

	{#if loading}
		<p class="mt-8 text-sm text-muted-foreground">Loading…</p>
	{:else if loadError}
		<p class="mt-8 text-sm text-destructive">{loadError}</p>
	{:else if accounts.length === 0}
		<Card.Root class="mt-8">
			<Card.Content class="flex flex-col items-center gap-4 py-12 text-center">
				<ConnectorIcon {connector} />
				<p class="font-medium">No {connector.label} accounts yet</p>
				<p class="max-w-sm text-sm text-muted-foreground">
					Connect one, then choose what your agent may do with it.
				</p>
				<Button onclick={addAccount}>
					<PlusIcon />
					Connect {connector.label}
				</Button>
			</Card.Content>
		</Card.Root>
	{:else}
		<h2 class="mt-8 mb-3 text-sm font-medium tracking-wide text-muted-foreground uppercase">
			{accounts.length === 1 ? '1 account' : `${accounts.length} accounts`}
		</h2>
		<ul class="flex flex-col gap-4">
			{#each accounts as conn (conn.id)}
				<li id={`account-${conn.id}`} class="scroll-mt-24">
					<AccountCard
						{conn}
						showServer={!!conn.identity && sharedAddresses.has(conn.identity.trim().toLowerCase())}
						highlighted={highlightedId === conn.id}
						onchange={upsert}
						onremove={(id) => (connections = connections.filter((c) => c.id !== id))}
						onedit={edit}
					/>
				</li>
			{/each}
		</ul>
	{/if}
</div>

<ConnectDialog {connector} bind:open={connectOpen} {grantFor} {connections} onsaved={upsert} />
<EditAccountDialog account={editing} bind:open={editOpen} onsaved={upsert} onfailed={refresh} />
