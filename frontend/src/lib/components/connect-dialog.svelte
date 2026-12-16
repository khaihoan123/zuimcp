<script lang="ts">
	import CheckIcon from '@lucide/svelte/icons/check';
	import ConnectorIcon from '$lib/components/connector-icon.svelte';
	import MailSecurityAdvanced, {
		securityPayload,
		type SecurityChoice
	} from '$lib/components/mail-security-advanced.svelte';
	import PasswordInput from '$lib/components/password-input.svelte';
	import PermissionPicker from '$lib/components/permission-picker.svelte';
	import { Button } from '$lib/components/ui/button';
	import * as Dialog from '$lib/components/ui/dialog';
	import { Input } from '$lib/components/ui/input';
	import { Label } from '$lib/components/ui/label';
	import type { Connector } from '$lib/config';
	import { request, savePermissions, type Connection, type Permission } from '$lib/connections';

	/**
	 * Connecting an account in two steps: the login (checked by the server
	 * before it's saved), then what the agent may do with it. `grantFor` opens
	 * straight on the second step, for an account connected elsewhere (Gmail's
	 * sign-in page).
	 */
	let {
		connector,
		open = $bindable(false),
		grantFor = null,
		connections = [],
		onsaved
	}: {
		connector: Connector;
		open?: boolean;
		grantFor?: Connection | null;
		connections?: Connection[];
		onsaved: (conn: Connection) => void;
	} = $props();

	let step = $state<'login' | 'permissions'>('login');
	let created = $state<Connection | null>(null);
	let permissions = $state<Permission[]>([]);
	let submitting = $state(false);
	let error = $state('');

	let form = $state(emptyForm());
	let odooForm = $state({ display_name: '', url: '', database: '', login: '', api_key: '' });
	/** True once the user types a server name, so the address no longer fills it in. */
	let hostTouched = false;
	let smtpHostTouched = false;

	function emptyForm() {
		return {
			display_name: '',
			host: '',
			port: 993,
			security: 'auto' as SecurityChoice,
			email: '',
			password: '',
			smtp_host: '',
			smtp_port: 587,
			smtp_security: 'auto' as SecurityChoice
		};
	}

	// Each time the dialog opens: a blank login form, or the permissions of `grantFor`.
	let wasOpen = false;
	$effect(() => {
		if (open && !wasOpen) reset();
		wasOpen = open;
	});

	function reset() {
		error = '';
		submitting = false;
		form = emptyForm();
		odooForm = { display_name: '', url: '', database: '', login: '', api_key: '' };
		hostTouched = smtpHostTouched = false;
		if (grantFor) {
			showPermissions(grantFor);
		} else {
			step = 'login';
			created = null;
		}
	}

	function showPermissions(conn: Connection) {
		created = conn;
		permissions = conn.permissions.map((p) => ({ ...p }));
		step = 'permissions';
	}

	let sameAddressNames = $derived(
		(created?.same_address_as ?? [])
			.map((id) => connections.find((c) => c.id === id)?.display_name)
			.filter(Boolean)
			.map((name) => `'${name}'`)
			.join(', ')
	);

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
	let emailDomain = $derived(domainOf(form.email));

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

	async function connect(e: SubmitEvent) {
		e.preventDefault();
		submitting = true;
		error = '';
		try {
			const conn =
				connector.id === 'odoo'
					? await request('/api/connections/odoo', 'POST', odooForm)
					: await request('/api/connections/imap', 'POST', {
							...form,
							security: securityPayload(form.security),
							smtp_security: securityPayload(form.smtp_security)
						});
			onsaved(conn);
			showPermissions(conn);
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not connect';
		} finally {
			submitting = false;
		}
	}

	async function grant(e: SubmitEvent) {
		e.preventDefault();
		if (!created) return;
		submitting = true;
		error = '';
		try {
			const updated = await savePermissions(
				created.id,
				Object.fromEntries(permissions.map((p) => [p.capability, p.allowed]))
			);
			onsaved({ ...updated, same_address_as: created.same_address_as });
			open = false;
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not save';
		} finally {
			submitting = false;
		}
	}
</script>

<Dialog.Root bind:open>
	<Dialog.Content>
		{#if step === 'login'}
			<Dialog.Header>
				<Dialog.Title class="flex items-center gap-2">
					<ConnectorIcon {connector} class="size-8" />
					Connect {connector.label}
				</Dialog.Title>
				<Dialog.Description>
					We check the login before saving it, and store it encrypted.
				</Dialog.Description>
			</Dialog.Header>

			<form class="flex flex-col gap-3" onsubmit={connect}>
				{#if connector.id === 'odoo'}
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
							when the key expires. Administrators can choose Persistent Key; other users up to 3
							months. Odoo 13 and older have no API keys: use the password of an Odoo user made just
							for your agent. Your agent gets that Odoo user's access rights, limited further by what
							you allow here.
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
						<PasswordInput id="password" bind:value={form.password} required autocomplete="off" />
						<p class="text-xs text-muted-foreground">
							Gmail, Yahoo and iCloud need an app password, not your normal one.
						</p>
					</div>
					<div class="flex gap-3">
						<div class="flex min-w-0 flex-1 flex-col gap-1.5">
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
							<Input id="port" type="number" bind:value={form.port} required class="w-20 sm:w-24" />
						</div>
					</div>
					<div class="flex gap-3">
						<div class="flex min-w-0 flex-1 flex-col gap-1.5">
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
								class="w-20 sm:w-24"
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
				{#if error}
					<p class="text-sm text-destructive">{error}</p>
				{/if}
				<div class="mt-1 flex justify-end gap-2">
					<Dialog.Close>
						{#snippet child({ props })}
							<Button {...props} type="button" variant="outline">Cancel</Button>
						{/snippet}
					</Dialog.Close>
					<Button type="submit" disabled={submitting}>
						{submitting ? 'Checking…' : 'Connect'}
					</Button>
				</div>
			</form>
		{:else if created}
			<Dialog.Header>
				<Dialog.Title class="flex items-center gap-2">
					<span
						class="grid size-8 shrink-0 place-items-center rounded-full bg-green-600/15 text-green-600 dark:text-green-400"
					>
						<CheckIcon class="size-4" />
					</span>
					{grantFor ? 'Connected' : 'Connected and working'}
				</Dialog.Title>
				<Dialog.Description>
					<strong class="text-foreground">{created.display_name}</strong>
					{#if created.identity && created.identity !== created.display_name}
						· {created.identity}
					{/if}
					<br />
					What may your agent do with it? You can change this any time.
				</Dialog.Description>
			</Dialog.Header>

			<form class="flex flex-col gap-4" onsubmit={grant}>
				<PermissionPicker bind:permissions />

				{#if sameAddressNames}
					<p
						class="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-sm text-amber-700 dark:text-amber-400"
					>
						This address is also connected as {sameAddressNames}, a different mailbox. That's
						normal while moving mail (for example from cPanel to Google). Your agent will ask which
						one to use, so clear names help.
					</p>
				{/if}
				{#if !permissions.some((p) => p.allowed)}
					<p class="text-sm text-muted-foreground">
						Nothing chosen: your agent will see this account but can't do anything with it.
					</p>
				{/if}
				{#if error}
					<p class="text-sm text-destructive">{error}</p>
				{/if}
				<div class="flex justify-end gap-2">
					<Dialog.Close>
						{#snippet child({ props })}
							<Button {...props} type="button" variant="outline">Skip for now</Button>
						{/snippet}
					</Dialog.Close>
					<Button type="submit" disabled={submitting}>
						{submitting ? 'Saving…' : 'Done'}
					</Button>
				</div>
			</form>
		{/if}
	</Dialog.Content>
</Dialog.Root>
