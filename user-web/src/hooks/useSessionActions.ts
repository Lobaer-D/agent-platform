import { useCallback, useState } from 'react';

import type { SessionRecord } from '@/api';

interface Options {
	onRename: (session: SessionRecord, name: string) => Promise<void>;
	onDelete: (session: SessionRecord) => Promise<void>;
}

/**
 * Dialog state and handlers shared by the chat and spaces pages.
 *
 * The dialogs close themselves through `onOpenChange(false)` after a
 * successful confirm; pages wire `onOpenChange` to `closeRename` /
 * `closeDelete` so the target is cleared either way.
 */
export function useSessionActions({ onRename, onDelete }: Options) {
	const [renameTarget, setRenameTarget] = useState<SessionRecord | null>(null);
	const [deleteTarget, setDeleteTarget] = useState<SessionRecord | null>(null);

	const openRename = useCallback((session: SessionRecord) => setRenameTarget(session), []);
	const openDelete = useCallback((session: SessionRecord) => setDeleteTarget(session), []);
	const closeRename = useCallback(() => setRenameTarget(null), []);
	const closeDelete = useCallback(() => setDeleteTarget(null), []);

	const confirmRename = useCallback(
		async (name: string) => {
			if (!renameTarget) return;
			await onRename(renameTarget, name);
		},
		[onRename, renameTarget],
	);

	const confirmDelete = useCallback(async () => {
		if (!deleteTarget) return;
		await onDelete(deleteTarget);
	}, [onDelete, deleteTarget]);

	return {
		renameTarget,
		deleteTarget,
		openRename,
		openDelete,
		closeRename,
		closeDelete,
		confirmRename,
		confirmDelete,
	};
}
