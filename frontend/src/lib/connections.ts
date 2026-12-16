/** Connected accounts as /api/connections returns them, and helpers shared by
 * the connector pages. */

export type Permission = { capability: string; allowed: boolean };

export type Connection = {
	id: number;
	service_type: string;
	display_name: string;
	status: string;
	/** The mailbox address, or the Odoo login, host and database. */
	identity: string | null;
	/** Where a mailbox lives: "Google", "Microsoft" or the IMAP host. */
	server: string | null;
	/** Non-secret login settings to prefill the edit form (host, url, ...). */
	settings: Record<string, string | number>;
	permissions: Permission[];
	/** Only on a newly created account: other accounts with the same address. */
	same_address_as?: number[];
};

/** Accounts with a login form (password / API key) rather than OAuth. */
export const editableLogin = new Set(['imap', 'odoo']);

/** Where an account lives in the dashboard, e.g. from an Activity entry. */
export function accountHref(id: number, serviceType: string): string {
	return `/dashboard/connectors/${serviceType}#account-${id}`;
}

export async function loadConnections(): Promise<Connection[]> {
	const res = await fetch('/api/connections');
	if (!res.ok) throw new Error('Failed to load accounts');
	return res.json();
}

/** A JSON request that throws the server's `detail` message on failure. */
export async function request<T = Connection>(url: string, method: string, body?: unknown): Promise<T> {
	const res = await fetch(url, {
		method,
		headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
		body: body === undefined ? undefined : JSON.stringify(body)
	});
	const data = await res.json().catch(() => ({}));
	if (!res.ok) throw new Error(data.detail ?? 'Something went wrong');
	return data;
}

/** Saves several permissions at once and returns the updated account. */
export function savePermissions(id: number, permissions: Record<string, boolean>) {
	return request(`/api/connections/${id}/permissions`, 'PATCH', { permissions });
}
