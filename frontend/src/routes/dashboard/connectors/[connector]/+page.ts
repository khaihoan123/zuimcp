import { error } from '@sveltejs/kit';
import { connectorFor } from '$lib/config';

export function load({ params }) {
	const connector = connectorFor(params.connector);
	if (!connector || connector.availability !== 'available') error(404, 'Unknown connector');
	return { connector };
}
