<script lang="ts">
	import MailSecurityAdvanced, {
		securityPayload,
		type MailSecurity,
		type SecurityChoice
	} from '$lib/components/mail-security-advanced.svelte';
	import PasswordInput from '$lib/components/password-input.svelte';
	import { Button } from '$lib/components/ui/button';
	import * as Dialog from '$lib/components/ui/dialog';
	import { Input } from '$lib/components/ui/input';
	import { Label } from '$lib/components/ui/label';
	import { editableLogin, request, type Connection } from '$lib/connections';

	/** Editing an account: the name for every account, plus the login for
	 * password / API-key accounts (checked by the server before it's saved). */
	let {
		account,
		open = $bindable(false),
		onsaved,
		onfailed
	}: {
		account: Connection | null;
		open?: boolean;
		onsaved: (conn: Connection) => void;
		/** A rename may have gone through before the login check failed. */
		onfailed: () => void;
	} = $props();

	let saving = $state(false);
	let error = $state('');
	let name = $state('');
	let imapEdit = $state({
		host: '',
		port: 993,
		security: 'auto' as SecurityChoice,
		smtp_host: '',
		smtp_port: 587,
		smtp_security: 'auto' as SecurityChoice,
		password: ''
	});
	let odooEdit = $state({ url: '', database: '', login: '', api_key: '' });

	let wasOpen = false;
	$effect(() => {
		if (open && !wasOpen && account) reset(account);
		wasOpen = open;
	});

	function reset(conn: Connection) {
		const s = conn.settings ?? {};
		name = conn.display_name;
		error = '';
		imapEdit = {
			host: String(s.host ?? ''),
			port: Number(s.port ?? 993),
			// Detected again on save unless chosen under Advanced.
			security: 'auto',
			smtp_host: String(s.smtp_host ?? ''),
			smtp_port: Number(s.smtp_port ?? 587),
			smtp_security: 'auto',
			password: ''
		};
		odooEdit = {
			url: String(s.url ?? ''),
			database: String(s.database ?? ''),
			login: String(s.login ?? ''),
			api_key: ''
		};
	}

	/** Saves the name, then the login. */
	async function save(e: SubmitEvent) {
		e.preventDefault();
		const conn = account;
		if (!conn) return;
		saving = true;
		error = '';
		try {
			let updated: Connection | null = null;
			const newName = name.trim();
			if (newName && newName !== conn.display_name) {
				updated = await request(`/api/connections/${conn.id}`, 'PATCH', { display_name: newName });
			}
			if (conn.service_type === 'imap') {
				updated = await request(`/api/connections/${conn.id}/imap`, 'PUT', {
					...imapEdit,
					security: securityPayload(imapEdit.security),
					smtp_security: securityPayload(imapEdit.smtp_security)
				});
			} else if (conn.service_type === 'odoo') {
				updated = await request(`/api/connections/${conn.id}/odoo`, 'PUT', odooEdit);
			}
			if (updated) onsaved(updated);
			open = false;
		} catch (err) {
			error = err instanceof Error ? err.message : 'Something went wrong';
			onfailed();
		} finally {
			saving = false;
		}
	}
</script>

<Dialog.Root bind:open>
	<Dialog.Content>
		<Dialog.Header>
			<Dialog.Title>Edit {account?.display_name ?? ''}</Dialog.Title>
			<Dialog.Description>
				{#if account && editableLogin.has(account.service_type)}
					We check the new login before saving it, and store it encrypted. Leave the
					{account.service_type === 'odoo' ? 'API key' : 'password'} empty to keep the current one.
				{:else}
					This account signs in with its provider, so only the name can be changed here.
				{/if}
			</Dialog.Description>
		</Dialog.Header>

		<form class="flex flex-col gap-3" onsubmit={save}>
			<div class="flex flex-col gap-1.5">
				<Label for="edit_name">Display name</Label>
				<Input id="edit_name" type="text" bind:value={name} required />
			</div>

			{#if account?.service_type === 'odoo'}
				<div class="flex flex-col gap-1.5">
					<Label for="edit_odoo_url">Odoo URL</Label>
					<Input id="edit_odoo_url" type="url" bind:value={odooEdit.url} required />
				</div>
				<div class="flex flex-col gap-1.5">
					<Label for="edit_odoo_database">Database</Label>
					<Input
						id="edit_odoo_database"
						type="text"
						bind:value={odooEdit.database}
						required
						autocomplete="off"
					/>
				</div>
				<div class="flex flex-col gap-1.5">
					<Label for="edit_odoo_login">Login</Label>
					<Input
						id="edit_odoo_login"
						type="text"
						bind:value={odooEdit.login}
						required
						autocomplete="off"
					/>
				</div>
				<div class="flex flex-col gap-1.5">
					<Label for="edit_odoo_key">New API key</Label>
					<PasswordInput
						id="edit_odoo_key"
						bind:value={odooEdit.api_key}
						placeholder="Leave empty to keep the current key"
						autocomplete="off"
					/>
					<p class="text-xs text-muted-foreground">
						In Odoo: your avatar → My Profile (or Preferences) → Account Security → New API Key. Pick
						a long Duration so it doesn't expire tomorrow.
					</p>
				</div>
			{:else if account?.service_type === 'imap'}
				<div class="flex flex-col gap-1">
					<p class="text-sm font-medium">Email address</p>
					<p class="text-sm">{account.settings?.email ?? account.identity}</p>
					<p class="text-xs text-muted-foreground">
						A different address is a different mailbox: add it as a new account instead.
					</p>
				</div>
				<div class="flex gap-3">
					<div class="flex min-w-0 flex-1 flex-col gap-1.5">
						<Label for="edit_host">IMAP host</Label>
						<Input id="edit_host" type="text" bind:value={imapEdit.host} required />
					</div>
					<div class="flex flex-col gap-1.5">
						<Label for="edit_port">Port</Label>
						<Input id="edit_port" type="number" bind:value={imapEdit.port} required class="w-20 sm:w-24" />
					</div>
				</div>
				<div class="flex gap-3">
					<div class="flex min-w-0 flex-1 flex-col gap-1.5">
						<Label for="edit_smtp_host">SMTP host</Label>
						<Input id="edit_smtp_host" type="text" bind:value={imapEdit.smtp_host} required />
					</div>
					<div class="flex flex-col gap-1.5">
						<Label for="edit_smtp_port">Port</Label>
						<Input
							id="edit_smtp_port"
							type="number"
							bind:value={imapEdit.smtp_port}
							required
							class="w-20 sm:w-24"
						/>
					</div>
				</div>
				<MailSecurityAdvanced
					idPrefix="edit_"
					bind:security={imapEdit.security}
					bind:smtpSecurity={imapEdit.smtp_security}
					detected={{
						security: account.settings?.security as MailSecurity | undefined,
						smtp_security: account.settings?.smtp_security as MailSecurity | undefined
					}}
				/>
				<div class="flex flex-col gap-1.5">
					<Label for="edit_password">New password</Label>
					<PasswordInput
						id="edit_password"
						bind:value={imapEdit.password}
						placeholder="Leave empty to keep the current password"
						autocomplete="off"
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
				<Button type="submit" disabled={saving}>
					{saving ? 'Checking…' : 'Save'}
				</Button>
			</div>
		</form>
	</Dialog.Content>
</Dialog.Root>
