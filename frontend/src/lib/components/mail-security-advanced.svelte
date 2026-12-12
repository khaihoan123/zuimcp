<script lang="ts" module>
	/** How a mail connection is encrypted, for IMAP and SMTP alike; matches the
	 * backend's MailSecurity. There is deliberately no "none": the password
	 * never goes over an unencrypted connection. */
	export type MailSecurity = 'ssl' | 'starttls';
	/** 'auto': the backend tries the port's usual method, then the other. */
	export type SecurityChoice = MailSecurity | 'auto';

	/** What the API expects: null means detect it. */
	export function securityPayload(choice: SecurityChoice): MailSecurity | null {
		return choice === 'auto' ? null : choice;
	}

	const LABELS: Record<MailSecurity, string> = { ssl: 'SSL/TLS', starttls: 'STARTTLS' };
</script>

<script lang="ts">
	import ChevronRightIcon from '@lucide/svelte/icons/chevron-right';
	import { Label } from '$lib/components/ui/label';

	let {
		idPrefix = '',
		security = $bindable('auto'),
		smtpSecurity = $bindable('auto'),
		detected
	}: {
		idPrefix?: string;
		security?: SecurityChoice;
		smtpSecurity?: SecurityChoice;
		/** What the saved account uses, shown in the edit form. */
		detected?: { security?: MailSecurity; smtp_security?: MailSecurity };
	} = $props();

	// Closed unless a method was already chosen by hand.
	let open = $state(security !== 'auto' || smtpSecurity !== 'auto');

	const selectClass =
		'h-8 w-full rounded-lg border border-input bg-transparent px-2 text-base transition-colors outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 md:text-sm dark:bg-input/30';
</script>

<div class="flex flex-col gap-3">
	<button
		type="button"
		class="flex w-fit items-center gap-1 text-xs text-muted-foreground transition-colors hover:text-foreground"
		aria-expanded={open}
		onclick={() => (open = !open)}
	>
		<ChevronRightIcon class="size-3.5 transition-transform {open ? 'rotate-90' : ''}" />
		Advanced: connection security
	</button>
	{#if open}
		<div class="flex flex-col gap-3 rounded-lg border border-border p-3">
			<p class="text-xs text-muted-foreground">
				Detected automatically when you connect. Change it only if your provider says so. Both
				options are encrypted.
			</p>
			<div class="flex gap-3">
				<div class="flex flex-1 flex-col gap-1.5">
					<Label for="{idPrefix}security">Incoming (IMAP)</Label>
					<select id="{idPrefix}security" bind:value={security} class={selectClass}>
						<option value="auto">Auto-detect</option>
						<option value="ssl">SSL/TLS</option>
						<option value="starttls">STARTTLS</option>
					</select>
					{#if detected?.security}
						<p class="text-xs text-muted-foreground">Now: {LABELS[detected.security]}</p>
					{/if}
				</div>
				<div class="flex flex-1 flex-col gap-1.5">
					<Label for="{idPrefix}smtp_security">Outgoing (SMTP)</Label>
					<select id="{idPrefix}smtp_security" bind:value={smtpSecurity} class={selectClass}>
						<option value="auto">Auto-detect</option>
						<option value="ssl">SSL/TLS</option>
						<option value="starttls">STARTTLS</option>
					</select>
					{#if detected?.smtp_security}
						<p class="text-xs text-muted-foreground">Now: {LABELS[detected.smtp_security]}</p>
					{/if}
				</div>
			</div>
		</div>
	{/if}
</div>
