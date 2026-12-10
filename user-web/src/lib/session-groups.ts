import type { SessionView } from '@/api';
import { isTemporaryWorkspaceId, type Space } from '@/api/platform';

export interface SessionGroups {
	/** Sessions grouped by the id of a space the user can see. */
	bySpace: Map<string, SessionView[]>;
	/** Sessions created without a space. */
	temporary: SessionView[];
	/** Sessions whose workspace belongs to no visible space (pre-space data). */
	legacy: SessionView[];
}

/**
 * Split a session list into space-owned, temporary and legacy groups.
 *
 * A session belongs to a space when its `workspace_id` matches a space
 * returned by the spaces API. Temporary sessions use the `tmp_` prefix;
 * anything else predates spaces and is kept under "previous sessions".
 */
export function groupSessions(spaces: Space[], sessions: SessionView[]): SessionGroups {
	const known = new Set(spaces.map((space) => space.id));
	const bySpace = new Map<string, SessionView[]>();
	const temporary: SessionView[] = [];
	const legacy: SessionView[] = [];
	for (const view of sessions) {
		const workspaceId = view.session.config.workspace_id;
		if (workspaceId && known.has(workspaceId)) {
			const list = bySpace.get(workspaceId) ?? [];
			list.push(view);
			bySpace.set(workspaceId, list);
		} else if (isTemporaryWorkspaceId(workspaceId)) {
			temporary.push(view);
		} else {
			legacy.push(view);
		}
	}
	return { bySpace, temporary, legacy };
}
