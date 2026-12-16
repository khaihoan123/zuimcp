import { redirect } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';

// Accounts now live on their connector's page (/dashboard/connectors/<id>);
// keep old links and bookmarks working.
export const load: PageServerLoad = () => {
	redirect(308, '/dashboard/connectors');
};
