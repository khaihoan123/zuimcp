<script lang="ts">
	import { onMount } from 'svelte';
	import { replaceState } from '$app/navigation';
	import CheckIcon from '@lucide/svelte/icons/check';
	import PlusIcon from '@lucide/svelte/icons/plus';
	import ConnectorIcon from '$lib/components/connector-icon.svelte';
	import { Badge } from '$lib/components/ui/badge';
	import { Button } from '$lib/components/ui/button';
	import * as Card from '$lib/components/ui/card';
	import * as Dialog from '$lib/components/ui/dialog';
	import { Input } from '$lib/components/ui/input';
	import PasswordInput from '$lib/components/password-input.svelte';
	import MailSecurityAdvanced, {
		securityPayload,
		type SecurityChoice
	} from '$lib/components/mail-security-advanced.svelte';
	import { Label } from '$lib/components/ui/label';
	import { serviceCategories, type Connector } from '$lib/config';

	type Connection = {
		id: number;
		service_type: string;
		display_name: string;
		status: string;
		permissions: { capability: string; allowed: boolean }[];
	};

	let connections = $state<Connection[]>([]);
	let loadError = $state('');

	/** The connector whose dialog is open, or null. */
	let connecting = $state<Connector | null>(null);
	let dialogOpen = $state(false);
	let addSubmitting = $state(false);
	let addError = $state('');
	let addedName = $state('');
	let form = $state({
		display_name: '',
		host: '',
		port: 993,
		security: 'auto' as SecurityChoice,
		email: '',
		password: '',
		smtp_host: '',
		smtp_port: 587,
		smtp_security: 'auto' as SecurityChoice
	});
	/** True until the user edits smtp_host directly, so it tracks host for
	 * providers that use the same base domain (mail.example.com for both). */
	let smtpHostTouched = false;
	let hostTouched = false;

	/** Odoo 8 to 19 — the backend detects the version and picks the API. */
	let odooForm = $state({ display_name: '', url: '', database: '', login: '', api_key: '' });

	/** Set after returning from an OAuth connect (e.g. Gmail). */
	let reconnected = $state(false);
	let oauthError = $state('');
	/** Other accounts with the new account's address that are a different
	 * mailbox (allowed, e.g. old cPanel + new Gmail during a migration). */
	let sameAddressIds = $state<number[]>([]);
	let sameAddressNames = $derived(
		sameAddressIds.map((id) => `'${nameOf(id)}'`).join(', ')
	);

	function nameOf(id: number | null): string {
		return connections.find((c) => c.id === id)?.display_name ?? 'this account';
	}

	/** Error codes the OAuth callback redirects back with (api/gmail_oauth.py). */
	const oauthErrors: Record<string, string> = {
		not_configured:
			"Gmail isn't set up on this server yet. The administrator needs to add a Google OAuth client (GMAIL_OAUTH_CLIENT_ID).",
		not_logged_in: 'Your session ended. Log in again, then connect the account again.',
		invalid_state: "That Google sign-in expired or didn't start in this browser. Please try again.",
		access_denied: "You cancelled on Google's screen, so nothing was connected.",
		missing_scope:
			"Google didn't give access to the mailbox. Try again and keep the Gmail permission ticked."
	};

	/** Errors that name an account. The URL only carries its id (never an
	 * address: URLs end up in server logs), so the name comes from the list. */
	function oauthErrorMessage(error: string, connectionId: number | null): string {
		const name = nameOf(connectionId);
		if (error === 'already_connected') {
			return `This Gmail account is already connected as '${name}'.`;
		}
		if (error === 'connected_with_google_imap') {
			return `This address is already connected with IMAP on Google's own server as '${name}', which is the same mailbox. To use Gmail instead, disconnect that IMAP account first (on the Accounts page). Gmail is recommended: no app password needed.`;
		}
		if (error === 'wrong_account') {
			return `You signed in to a different Google account than the one '${name}' uses. Click Reconnect again and choose that account.`;
		}
		return oauthErrors[error] ?? 'Google sign-in failed. Please try again.';
	}

	function countFor(serviceType: string) {
		return connections.filter((c) => c.service_type === serviceType).length;
	}

	function idParam(value: string | null): number | null {
		const id = Number(value);
		return value && Number.isInteger(id) ? id : null;
	}

	/** Reads and then removes the result params the OAuth callback added, so a
	 * page reload doesn't show the message again. Messages are built after the
	 * connections load, because the params only hold ids. */
	function takeOAuthResult() {
		const url = new URL(window.location.href);
		const params = new URLSearchParams(url.searchParams);
		for (const key of ['gmail_connected', 'gmail_error', 'reconnected', 'connection', 'same_address_as']) {
			url.searchParams.delete(key);
		}
		if (params.has('gmail_connected') || params.has('gmail_error')) replaceState(url, {});
		return params;
	}

	function showOAuthResult(params: URLSearchParams) {
		const connected = idParam(params.get('gmail_connected'));
		const error = params.get('gmail_error');
		if (connected !== null) {
			addedName = nameOf(connected);
			reconnected = params.get('reconnected') === '1';
			sameAddressIds = (params.get('same_address_as') ?? '')
				.split(',')
				.map(idParam)
				.filter((id): id is number => id !== null);
		} else if (error) {
			oauthError = oauthErrorMessage(error, idParam(params.get('connection')));
		}
	}

	onMount(async () => {
		const oauthResult = takeOAuthResult();
		try {
			const res = await fetch('/api/connections');
			if (!res.ok) throw new Error('Failed to load connections');
			connections = await res.json();
		} catch (e) {
			loadError = e instanceof Error ? e.message : 'Something went wrong';
		}
		showOAuthResult(oauthResult);
	});

	function openConnect(connector: Connector) {
		if (connector.oauthStart) {
			// OAuth connectors have no form: the provider's own sign-in page asks.
			window.location.href = connector.oauthStart;
			return;
		}
		connecting = connector;
		addError = '';
		addedName = '';
		sameAddressIds = [];
		form = {
			display_name: '',
			host: '',
			port: 993,
			security: 'auto',
			email: '',
			password: '',
			smtp_host: '',
			smtp_port: 587,
			smtp_security: 'auto'
		};
		smtpHostTouched = false;
		hostTouched = false;
		odooForm = { display_name: '', url: '', database: '', login: '', api_key: '' };
		dialogOpen = true;
	}

	// Providers whose servers we can fill in from the address alone. Others
	// (company domains, cPanel, Workspace on a custom domain) are typed in.
	const KNOWN_PROVIDERS: Record<string, { host: string; smtp_host: string; smtp_port: number }> = {
		'gmail.com': { host: 'imap.gmail.com', smtp_host: 'smtp.gmail.com', smtp_port: 465 },
		'googlemail.com': { host: 'imap.gmail.com', smtp_host: 'smtp.gmail.com', smtp_port: 465 },
		'yahoo.com': { host: 'imap.mail.yahoo.com', smtp_host: 'smtp.mail.yahoo.com', smtp_port: 465 },
		'icloud.com': { host: 'imap.mail.me.com', smtp_host: 'smtp.mail.me.com', smtp_port: 587 },
		'me.com': { host: 'imap.mail.me.com', smtp_host: 'smtp.mail.me.com', smtp_port: 587 }
	};

	const domainOf = (address: string) => address.split('@')[1]?.trim().toLowerCase() ?? '';
	const emailDomain = $derived(domainOf(form.email));

	function onEmailInput(value: string) {
		form.email = value;
		if (hostTouched) return;
		const known = KNOWN_PROVIDERS[domainOf(value)];
		form.host = known?.host ?? '';
		form.port = 993;
		if (!smtpHostTouched) {
			form.smtp_host = known?.smtp_host ?? '';
			form.smtp_port = known?.smtp_port ?? 587;
		}
	}

	// The SMTP server usually has the IMAP server's name, or "smtp." in place of "imap.".
	function smtpHostFor(imapHost: string) {
		if (imapHost.trim().toLowerCase() === 'outlook.office365.com') return 'smtp.office365.com';
		return imapHost.replace(/^imap\./i, 'smtp.');
	}

	function onHostInput(value: string) {
		hostTouched = true;
		form.host = value;
		if (!smtpHostTouched) form.smtp_host = smtpHostFor(value);
	}

	function onSmtpHostInput(value: string) {
		smtpHostTouched = true;
		form.smtp_host = value;
	}

	async function addConnection(e: SubmitEvent) {
		e.preventDefault();
		addSubmitting = true;
		addError = '';
		try {
			const isOdoo = connecting?.id === 'odoo';
			const res = await fetch(isOdoo ? '/api/connections/odoo' : '/api/connections/imap', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify(
					isOdoo
						? odooForm
						: {
								...form,
								security: securityPayload(form.security),
								smtp_security: securityPayload(form.smtp_security)
							}
				)
			});
			const body = await res.json();
			if (!res.ok) throw new Error(body.detail ?? 'Could not connect');
			connections = [...connections, body];
			addedName = body.display_name;
			sameAddressIds = body.same_address_as ?? [];
			dialogOpen = false;
		} catch (e) {
			addError = e instanceof Error ? e.message : 'Something went wrong';
		} finally {
			addSubmitting = false;
		}
	}
</script>

<svelte:head>
	<title>Connectors</title>
</svelte:head>

<div>
	<h1 class="text-2xl font-semibold">Connectors</h1>
	<p class="mt-2 text-sm text-muted-foreground">
		Pick a connector to link an account. You can connect several accounts per service, and
		they all work through your one MCP endpoint (top right).
	</p>

	{#if addedName && reconnected}
		<div
			class="mt-6 flex items-center gap-2 rounded-lg border border-green-600/30 bg-green-600/10 px-4 py-3 text-sm"
		>
			<CheckIcon class="size-4 text-green-600 dark:text-green-400" />
			<span>
				Reconnected <strong>{addedName}</strong>. It works again, with the same permissions as
				before.
			</span>
		</div>
	{:else if addedName}
		<div
			class="mt-6 flex items-center gap-2 rounded-lg border border-green-600/30 bg-green-600/10 px-4 py-3 text-sm"
		>
			<CheckIcon class="size-4 text-green-600 dark:text-green-400" />
			<span>
				Connected <strong>{addedName}</strong>. No capabilities are granted yet —
				<a class="text-primary underline-offset-4 hover:underline" href="/dashboard/accounts">
					choose what your agent may do
				</a>.
			</span>
		</div>
	{/if}

	{#if sameAddressIds.length > 0}
		<p
			class="mt-3 rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-700 dark:text-amber-400"
		>
			This address is also connected as {sameAddressNames}, a different mailbox. That's normal
			while moving mail (for example from cPanel to Gmail). Your agent will ask which one to use
			each time, so give them clear names on the
			<a class="underline underline-offset-4" href="/dashboard/accounts">Accounts page</a>, such as
			"Old cPanel mailbox".
		</p>
	{/if}

	{#if oauthError}
		<p
			class="mt-6 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive"
		>
			{oauthError}
		</p>
	{/if}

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
					{@const count = countFor(connector.id)}
					{#if connector.availability === 'available'}
						<button
							class="group flex flex-col gap-3 rounded-xl bg-card p-5 text-left ring-1 ring-foreground/10 transition-all hover:ring-2 hover:ring-primary/40 focus-visible:ring-2 focus-visible:ring-ring"
							onclick={() => openConnect(connector)}
						>
							<div class="flex items-start justify-between gap-2">
								<ConnectorIcon {connector} />
								{#if count > 0}
									<Badge variant="secondary">{count} connected</Badge>
								{/if}
							</div>
							<div>
								<p class="font-medium">{connector.label}</p>
								<p class="mt-1 text-sm text-muted-foreground">{connector.description}</p>
							</div>
							<span class="inline-flex items-center gap-1 text-sm font-medium text-primary">
								<PlusIcon class="size-4" />
								Connect
							</span>
						</button>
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

<!-- Connect dialog: keeps the catalogue in place behind it. -->
<Dialog.Root bind:open={dialogOpen}>
	<Dialog.Content>
		<Dialog.Header>
			<Dialog.Title class="flex items-center gap-2">
				{#if connecting}
					<ConnectorIcon connector={connecting} class="size-8" />
				{/if}
				Connect {connecting?.label ?? ''}
			</Dialog.Title>
			<Dialog.Description>
				We verify the credentials before saving them, and store them encrypted.
			</Dialog.Description>
		</Dialog.Header>

		<form class="flex flex-col gap-3" onsubmit={addConnection}>
			{#if connecting?.id === 'odoo'}
				<div class="flex flex-col gap-1.5">
					<Label for="odoo_url">Odoo URL</Label>
					<Input
						id="odoo_url"
						type="url"
						bind:value={odooForm.url}
						placeholder="https://mycompany.odoo.com"
						required
					/>
				</div>
				<div class="flex flex-col gap-1.5">
					<Label for="odoo_database">Database</Label>
					<Input
						id="odoo_database"
						type="text"
						bind:value={odooForm.database}
						placeholder="mycompany"
						required
						autocomplete="off"
					/>
				</div>
				<div class="flex flex-col gap-1.5">
					<Label for="odoo_login">Login</Label>
					<Input
						id="odoo_login"
						type="text"
						bind:value={odooForm.login}
						placeholder="you@example.com"
						required
						autocomplete="off"
					/>
				</div>
				<div class="flex flex-col gap-1.5">
					<Label for="odoo_api_key">API key (or password on Odoo 13 and older)</Label>
					<PasswordInput
						id="odoo_api_key"
						bind:value={odooForm.api_key}
						required
						autocomplete="off"
					/>
					<p class="text-xs text-muted-foreground">
						In Odoo: your avatar → My Profile (or Preferences) → Account Security → New API Key.
						Pick a long <strong>Duration</strong> — Odoo preselects 1 day, and the connection stops
						when the key expires. Administrators can choose Persistent Key; other users up to 3 months.
						Odoo 13 and older have no API keys: use the password of an Odoo user made just for
						your agent. Your agent gets that Odoo user's access rights, limited further by what you allow here.
					</p>
				</div>
				<div class="flex flex-col gap-1.5">
					<Label for="odoo_display_name">
						Display name <span class="font-normal text-muted-foreground">(optional)</span>
					</Label>
					<Input
						id="odoo_display_name"
						type="text"
						bind:value={odooForm.display_name}
						placeholder={odooForm.database.trim() && odooForm.login.trim()
							? `${odooForm.database.trim()} (${odooForm.login.trim()})`
							: 'Defaults to database (login)'}
					/>
				</div>
			{:else}
				<div class="flex flex-col gap-1.5">
					<Label for="email">Email address</Label>
					<Input
						id="email"
						type="email"
						value={form.email}
						oninput={(e) => onEmailInput(e.currentTarget.value)}
						placeholder="you@example.com"
						required
						autocomplete="off"
					/>
				</div>
				<div class="flex flex-col gap-1.5">
					<Label for="password">Password</Label>
					<PasswordInput
						id="password"
						bind:value={form.password}
						required
						autocomplete="off"
					/>
					<p class="text-xs text-muted-foreground">
						Gmail, Yahoo and iCloud need an app password, not your normal one.
					</p>
				</div>
				<div class="flex gap-3">
					<div class="flex flex-1 flex-col gap-1.5">
						<Label for="host">IMAP host</Label>
						<Input
							id="host"
							type="text"
							value={form.host}
							oninput={(e) => onHostInput(e.currentTarget.value)}
							placeholder={emailDomain ? `mail.${emailDomain}` : 'mail.example.com'}
							required
						/>
					</div>
					<div class="flex flex-col gap-1.5">
						<Label for="port">Port</Label>
						<Input
							id="port"
							type="number"
							bind:value={form.port}
							required
							class="w-24"
						/>
					</div>
				</div>
				<div class="flex gap-3">
					<div class="flex flex-1 flex-col gap-1.5">
						<Label for="smtp_host">SMTP host</Label>
						<Input
							id="smtp_host"
							type="text"
							value={form.smtp_host}
							oninput={(e) => onSmtpHostInput(e.currentTarget.value)}
							placeholder={emailDomain ? `mail.${emailDomain}` : 'mail.example.com'}
							required
						/>
					</div>
					<div class="flex flex-col gap-1.5">
						<Label for="smtp_port">Port</Label>
						<Input
							id="smtp_port"
							type="number"
							bind:value={form.smtp_port}
							required
							class="w-24"
						/>
					</div>
				</div>
				<MailSecurityAdvanced
					idPrefix=""
					bind:security={form.security}
					bind:smtpSecurity={form.smtp_security}
				/>
				<div class="flex flex-col gap-1.5">
					<Label for="display_name">
						Display name <span class="font-normal text-muted-foreground">(optional)</span>
					</Label>
					<Input
						id="display_name"
						type="text"
						bind:value={form.display_name}
						placeholder={form.email.trim() || 'Defaults to the email address'}
					/>
				</div>
			{/if}
			{#if addError}
				<p class="text-sm text-destructive">{addError}</p>
			{/if}
			<div class="mt-1 flex justify-end gap-2">
				<Dialog.Close>
					{#snippet child({ props })}
						<Button {...props} type="button" variant="outline">Cancel</Button>
					{/snippet}
				</Dialog.Close>
				<Button type="submit" disabled={addSubmitting}>
					{addSubmitting ? 'Connecting…' : 'Connect'}
				</Button>
			</div>
		</form>
	</Dialog.Content>
</Dialog.Root>
