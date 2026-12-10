import { Boxes } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';

import type { SessionRecord } from '@/api';
import { createPlatformSession, type Space } from '@/api/platform';
import { DeleteDialog } from '@/components/dialog/DeleteDialog';
import { RenameSessionDialog } from '@/components/dialog/RenameSessionDialog';
import { SpaceNameDialog } from '@/components/dialog/SpaceNameDialog';
import { SpaceSidebar } from '@/components/space/SpaceSidebar';
import {
	Empty,
	EmptyDescription,
	EmptyHeader,
	EmptyMedia,
	EmptyTitle,
} from '@/components/ui/empty';
import {
	SidebarProvider,
	SidebarTrigger,
	useSidebar,
} from '@/components/ui/sidebar';
import { AudioProvider } from '@/context/AudioContext';
import { useAgents } from '@/hooks/useAgents';
import { useSessionActions } from '@/hooks/useSessionActions';
import { useSessions } from '@/hooks/useSessions';
import { useSpaces } from '@/hooks/useSpaces';
import { useTranslation } from '@/i18n/useI18n';
import { clearClientExternalToolSelection } from '@/lib/client-external-tool-store';
import { ChatViewport } from '@/pages/chat/ChatViewport';

const LAST_AGENT_KEY = 'spaces_last_agent';

const SpacesPageInner = () => {
	const navigate = useNavigate();
	const {
		agentId: urlAgentId,
		spaceId: urlSpaceId,
		sessionId: urlSessionId,
	} = useParams<{
		agentId?: string;
		spaceId?: string;
		sessionId?: string;
	}>();
	const { t } = useTranslation();
	const { setOpenMobile } = useSidebar();
	const { agents } = useAgents();
	const {
		sessions,
		loading: sessionsLoading,
		error: sessionsError,
		refetch: refetchSessions,
		update: updateSession,
		remove: removeSession,
	} = useSessions(urlAgentId ?? null);
	const {
		spaces,
		loading: spacesLoading,
		error: spacesError,
		refetch: refetchSpaces,
		create: createSpace,
		rename: renameSpace,
		remove: removeSpace,
	} = useSpaces(urlAgentId ?? null);

	const [renameSpaceTarget, setRenameSpaceTarget] = useState<Space | null>(null);
	const [deleteSpaceTarget, setDeleteSpaceTarget] = useState<Space | null>(null);

	// Remember the agent this entry point was last used with, separately
	// from the chat page's key.
	useEffect(() => {
		if (urlAgentId) localStorage.setItem(LAST_AGENT_KEY, urlAgentId);
	}, [urlAgentId]);

	// Redirect: no agent in the URL → reopen the last one, else the first.
	useEffect(() => {
		if (urlAgentId || agents.length === 0) return;
		const remembered = localStorage.getItem(LAST_AGENT_KEY);
		const agent = agents.find((a) => a.id === remembered) ?? agents[0];
		navigate(`/spaces/${agent.id}`, { replace: true });
	}, [agents, urlAgentId, navigate]);

	// Sessions that belong to the selected space, newest first.
	const spaceSessions = useMemo(() => {
		if (!urlSpaceId) return [];
		return sessions
			.filter((view) => view.session.config.workspace_id === urlSpaceId)
			.sort((a, b) => b.session.updated_at.localeCompare(a.session.updated_at));
	}, [sessions, urlSpaceId]);

	// Redirect: the space in the URL no longer exists for this agent.
	useEffect(() => {
		if (!urlAgentId || !urlSpaceId || spacesLoading) return;
		if (spaces.some((space) => space.id === urlSpaceId)) return;
		navigate(`/spaces/${urlAgentId}`, { replace: true });
	}, [urlAgentId, urlSpaceId, spaces, spacesLoading, navigate]);

	// Redirect: open the most recent session when the space is entered,
	// and fall back to the space root when the URL names a session that
	// is not part of it.
	useEffect(() => {
		if (!urlAgentId || !urlSpaceId || sessionsLoading) return;
		const inSpace = spaceSessions.some((view) => view.session.id === urlSessionId);
		if (urlSessionId && !inSpace) {
			navigate(`/spaces/${urlAgentId}/${urlSpaceId}`, { replace: true });
			return;
		}
		if (!urlSessionId && spaceSessions.length > 0) {
			navigate(
				`/spaces/${urlAgentId}/${urlSpaceId}/${spaceSessions[0].session.id}`,
				{ replace: true },
			);
			// Mobile: auto-opening a session puts it in the chat area, so the
			// offcanvas must not stay over it.
			setOpenMobile(false);
		}
	}, [
		urlAgentId,
		urlSpaceId,
		urlSessionId,
		spaceSessions,
		sessionsLoading,
		navigate,
		setOpenMobile,
	]);

	const space = urlSpaceId
		? (spaces.find((item) => item.id === urlSpaceId) ?? null)
		: null;
	const activeSessionId = spaceSessions.some(
		(view) => view.session.id === urlSessionId,
	)
		? (urlSessionId ?? null)
		: null;
	const showSourceIcons =
		new Set(spaceSessions.map((view) => view.session.origin.type)).size > 1;

	const handleSelectAgent = (agentId: string) => {
		localStorage.setItem(LAST_AGENT_KEY, agentId);
		navigate(`/spaces/${agentId}`);
	};

	const handleSelectSpace = (target: Space) => {
		if (!urlAgentId) return;
		navigate(`/spaces/${urlAgentId}/${target.id}`);
	};

	const handleBack = () => {
		if (!urlAgentId) return;
		navigate(`/spaces/${urlAgentId}`);
	};

	const handleCreateSpace = async () => {
		if (!urlAgentId) return;
		try {
			const created = await createSpace();
			await refetchSpaces();
			navigate(`/spaces/${urlAgentId}/${created.id}`);
		} catch (error) {
			console.error(error);
		}
	};

	const handleCreateSession = async () => {
		if (!urlAgentId || !urlSpaceId) return;
		try {
			const res = await createPlatformSession(urlAgentId, urlSpaceId);
			await Promise.all([refetchSessions(), refetchSpaces()]);
			navigate(`/spaces/${urlAgentId}/${urlSpaceId}/${res.session_id}`);
			// Mobile: the session is now open in the chat area, so get the
			// offcanvas sidebar out of the way.
			setOpenMobile(false);
		} catch (error) {
			console.error(error);
		}
	};

	const handleRenameSpace = async (name: string) => {
		if (!urlAgentId || !renameSpaceTarget) return;
		await renameSpace(renameSpaceTarget.id, name);
		await refetchSpaces();
	};

	const handleDeleteSpace = async () => {
		if (!urlAgentId || !deleteSpaceTarget) return;
		try {
			await removeSpace(deleteSpaceTarget.id);
		} catch {
			// The client already toasted the 409 reason; the dialog still
			// closes because DeleteDialog resolves after onConfirm.
			return;
		}
		await refetchSpaces();
		if (deleteSpaceTarget.id === urlSpaceId) {
			navigate(`/spaces/${urlAgentId}`, { replace: true });
		}
	};

	const handleDeleteSession = async (session: SessionRecord) => {
		if (!urlAgentId) return;
		await removeSession(session.id);
		await refetchSpaces();
		clearClientExternalToolSelection(urlAgentId, session.id);
		if (session.id === urlSessionId && urlSpaceId) {
			navigate(`/spaces/${urlAgentId}/${urlSpaceId}`, { replace: true });
		}
	};

	const sessionActions = useSessionActions({
		onRename: async (session, name) => {
			await updateSession(session.id, { name });
		},
		onDelete: handleDeleteSession,
	});

	return (
		<div className="flex h-full w-full p-2 gap-2">
			<SpaceSidebar
				agents={agents}
				agentId={urlAgentId ?? null}
				onSelectAgent={handleSelectAgent}
				spaces={spaces}
				spacesLoading={spacesLoading}
				spacesError={spacesError}
				onRetrySpaces={() => void refetchSpaces()}
				spaceId={space?.id ?? null}
				spaceSessions={spaceSessions}
				sessionsLoading={sessionsLoading}
				sessionsError={sessionsError}
				onRetrySessions={() => void refetchSessions()}
				activeSessionId={activeSessionId}
				showSourceIcons={showSourceIcons}
				onSelectSpace={handleSelectSpace}
				onBack={handleBack}
				onCreateSpace={() => void handleCreateSpace()}
				onCreateSession={() => void handleCreateSession()}
				onRenameSpace={setRenameSpaceTarget}
				onDeleteSpace={setDeleteSpaceTarget}
				onOpenSession={(session) => {
					navigate(`/spaces/${urlAgentId}/${urlSpaceId}/${session.id}`);
					setOpenMobile(false);
				}}
				onRenameSession={sessionActions.openRename}
				onDeleteSession={sessionActions.openDelete}
			/>
			<div className="flex flex-1 min-w-0">
				{space ? (
					<ChatViewport
						agentId={urlAgentId ?? null}
						sessionId={activeSessionId}
						onSessionsChanged={refetchSessions}
					/>
				) : (
					<div className="flex flex-1 min-w-0 flex-col">
						{/* No ChatViewport here, so this page owns the only
						    mobile trigger for the offcanvas space list. */}
						<div className="flex items-center gap-2 p-2 md:hidden">
							<SidebarTrigger />
							<span className="text-sm text-muted-foreground">
								{t('chat.space.label')}
							</span>
						</div>
						<Empty className="m-auto border-none">
							<EmptyHeader>
								<EmptyMedia variant="icon">
									<Boxes />
								</EmptyMedia>
								<EmptyTitle>{t('chat.space.selectSpace')}</EmptyTitle>
								<EmptyDescription>{t('chat.space.newSpace')}</EmptyDescription>
							</EmptyHeader>
						</Empty>
					</div>
				)}
			</div>
			<RenameSessionDialog
				open={sessionActions.renameTarget !== null}
				onOpenChange={(open) => {
					if (!open) sessionActions.closeRename();
				}}
				currentName={
					sessionActions.renameTarget?.config.name ??
					sessionActions.renameTarget?.id ??
					''
				}
				onConfirm={sessionActions.confirmRename}
			/>
			<DeleteDialog
				open={sessionActions.deleteTarget !== null}
				onOpenChange={(open) => {
					if (!open) sessionActions.closeDelete();
				}}
				title={t('common.deleteTitle', {
					entity: t('dialog-session-delete.entity'),
					name: (() => {
						const raw =
							sessionActions.deleteTarget?.config.name ||
							sessionActions.deleteTarget?.id ||
							'';
						return raw.length > 30 ? `${raw.slice(0, 30)}…` : raw;
					})(),
				})}
				description={t('common.deleteDescription')}
				confirmLabel={t('dialog-session-delete.confirm')}
				onConfirm={sessionActions.confirmDelete}
			/>
			<SpaceNameDialog
				open={renameSpaceTarget !== null}
				onOpenChange={(open) => {
					if (!open) setRenameSpaceTarget(null);
				}}
				title={t('chat.space.renameTitle')}
				description={t('chat.space.renameDescription')}
				label={t('chat.space.nameLabel')}
				placeholder={t('chat.space.namePlaceholder')}
				currentName={renameSpaceTarget?.name ?? ''}
				onConfirm={handleRenameSpace}
			/>
			<DeleteDialog
				open={deleteSpaceTarget !== null}
				onOpenChange={(open) => {
					if (!open) setDeleteSpaceTarget(null);
				}}
				title={t('chat.space.deleteTitle')}
				description={t('chat.space.deleteDescription', {
					name: deleteSpaceTarget?.name ?? '',
				})}
				onConfirm={handleDeleteSpace}
			/>
		</div>
	);
};

export const SpacesPage = () => (
	<AudioProvider>
		<SidebarProvider defaultOpen>
			<SpacesPageInner />
		</SidebarProvider>
	</AudioProvider>
);
