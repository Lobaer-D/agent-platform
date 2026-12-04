import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback } from 'react';

import { createSpace, deleteSpace, listSpaces, renameSpace, type Space } from '@/api/platform';

const NO_SPACES: Space[] = [];
const SPACES_KEY = ['spaces'];

export function useSpaces(agentId: string | null) {
	const queryClient = useQueryClient();

	const {
		data,
		isPending,
		error,
		refetch: runRefetch,
	} = useQuery({
		queryKey: [...SPACES_KEY, agentId],
		queryFn: () => listSpaces(agentId as string),
		enabled: agentId !== null,
		staleTime: 0,
	});

	const invalidate = useCallback(
		() => queryClient.invalidateQueries({ queryKey: SPACES_KEY }),
		[queryClient],
	);

	const refetch = useCallback(async (): Promise<Space[]> => {
		const result = await runRefetch();
		return result.data ?? NO_SPACES;
	}, [runRefetch]);

	const create = useCallback(
		async (name?: string) => {
			if (!agentId) throw new Error('No agent selected');
			const space = await createSpace(agentId, name);
			await invalidate();
			return space;
		},
		[agentId, invalidate],
	);

	const rename = useCallback(
		async (spaceId: string, name: string) => {
			if (!agentId) throw new Error('No agent selected');
			const space = await renameSpace(agentId, spaceId, name);
			await invalidate();
			return space;
		},
		[agentId, invalidate],
	);

	const remove = useCallback(
		async (spaceId: string) => {
			if (!agentId) throw new Error('No agent selected');
			await deleteSpace(agentId, spaceId);
			await invalidate();
		},
		[agentId, invalidate],
	);

	return {
		spaces: data ?? NO_SPACES,
		loading: agentId !== null && isPending,
		error: error as Error | null,
		refetch,
		create,
		rename,
		remove,
	};
}
