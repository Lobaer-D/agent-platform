import { CircleAlert, MessageSquareDashed, Plus } from 'lucide-react';
import { useEffect, useMemo } from 'react';
import { useNavigate, useParams } from 'react-router-dom';

import { ChatViewport } from './ChatViewport';
import { createPlatformSession, isTemporaryWorkspaceId } from '@/api/platform';
import { DeleteDialog } from '@/components/dialog/DeleteDialog';
import { RenameSessionDialog } from '@/components/dialog/RenameSessionDialog';
import { AgentSelect } from '@/components/select/AgentSelect';
import { SessionGroup } from '@/components/session/SessionGroup';
import { ChatTourController } from '@/components/tour/ChatTourController';
import {
	Alert,
	AlertAction,
	AlertDescription,
	AlertTitle,
} from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import {
	Empty,
	EmptyDescription,
	EmptyHeader,
	EmptyMedia,
	EmptyTitle,
} from '@/components/ui/empty';
import {
	Sidebar,
	SidebarContent,
	SidebarGroup,
	SidebarGroupContent,
	SidebarGroupLabel,
	SidebarMenu,
	SidebarMenuSkeleton,
	SidebarProvider,
	useSidebar,
} from '@/components/ui/sidebar';
import { AudioProvider } from '@/context/AudioContext';
import { useAgents } from '@/hooks/useAgents';
import { useSessionActions } from '@/hooks/useSessionActions';
import { useSessions } from '@/hooks/useSessions';
import { useSpaces } from '@/hooks/useSpaces';
import { useTranslation } from '@/i18n/useI18n.ts';
import { clearClientExternalToolSelection } from '@/lib/client-external-tool-store';
import { groupSessions } from '@/lib/session-groups';

/**
 * The chat page's outer shell. Responsibilities split cleanly:
 *
 * - **This component** owns *which* `(agent, session)` is being
 *   viewed. The URL is the single source of truth: every selection
 *   (agent dropdown, session row, new session) is a ``navigate(...)``
 *   call. State is derived from ``useParams``, never duplicated in
 *   React state.
 * - **`ChatViewport`** owns *what* to render for that pair: messages,
 *   model selector, permission mode, workspace drawer, team sidebar.
 *
 * This page only lists temporary and legacy sessions. Sessions that
 * belong to a space live on the separate spaces page; a URL that points
 * at one is redirected there so old links keep working.
 *
 * @returns The chat page JSX.
 */
/** localStorage keys holding the last (agent, session) the user viewed. */
const LAST_AGENT_KEY = 'chat_last_agent';
const LAST_SESSION_KEY = 'chat_last_session';

const ChatPageInner = () => {
	const navigate = useNavigate();
	const {
		agentId: urlAgentId,
		sessionId: urlSessionId,
		memberId: urlMemberId,
	} = useParams<{
		agentId?: string;
		sessionId?: string;
		memberId?: string;
	}>();
	const { t } = useTranslation();
	const { agents } = useAgents();
	const {
		sessions,
		refetch: refetchSessions,
		update: updateSession,
		remove: removeSession,
	} = useSessions(urlAgentId ?? null);
	const {
		spaces,
		loading: spacesLoading,
		error: spacesError,
		refetch: refetchSpaces,
	} = useSpaces(urlAgentId ?? null);

	const { isMobile, setOpen, setOpenMobile } = useSidebar();

	const spaceIds = useMemo(() => new Set(spaces.map((space) => space.id)), [spaces]);
	const spacesReady = !spacesLoading && !spacesError;
	// Space-owned sessions belong to the spaces page. Keep fetching spaces
	// here only to filter them out of the chat list. Once spaces resolve we
	// exclude them exactly; until then (or if the query fails) only `tmp_`
	// sessions are provably not space-owned, so show exactly those rather
	// than leak space sessions in as "legacy".
	const visibleSessions = useMemo(
		() =>
			spacesReady
				? sessions.filter(
						(view) => !spaceIds.has(view.session.config.workspace_id ?? ''),
					)
				: sessions.filter((view) =>
						isTemporaryWorkspaceId(view.session.config.workspace_id),
					),
		[spacesReady, sessions, spaceIds],
	);

	const currentView =
		visibleSessions.find((v) => v.session.id === urlSessionId) ?? null;
	// Show a per-origin icon only when sessions actually mix sources —
	// a uniform list needs no disambiguation.
	const showSourceIcons =
		new Set(visibleSessions.map((v) => v.session.origin.type)).size > 1;
	const { temporary, legacy } = groupSessions(spaces, visibleSessions);

	// A URL pointing at a space session (old bookmark, shared link) is
	// handed to the spaces page instead of silently opening another chat.
	const urlSessionIsSpace = useMemo(() => {
		if (!urlSessionId) return false;
		const workspaceId = sessions.find((v) => v.session.id === urlSessionId)
			?.session.config.workspace_id;
		return Boolean(workspaceId && spaceIds.has(workspaceId));
	}, [urlSessionId, sessions, spaceIds]);

	useEffect(() => {
		if (!urlAgentId || !urlSessionId || spacesLoading || !urlSessionIsSpace) {
			return;
		}
		const workspaceId = sessions.find((v) => v.session.id === urlSessionId)
			?.session.config.workspace_id;
		if (workspaceId) {
			navigate(`/spaces/${urlAgentId}/${workspaceId}/${urlSessionId}`, {
				replace: true,
			});
		}
	}, [
		urlAgentId,
		urlSessionId,
		spacesLoading,
		urlSessionIsSpace,
		sessions,
		navigate,
	]);

	// "Inner focus" — when the URL carries a third `:memberId` segment
	// the user is drilling into a team member's chat. The main sidebar
	// stays anchored on the outer (leader) session; only the chat
	// viewport follows this inner focus.
	const focusedMember = urlMemberId
		? (currentView?.team?.members.find((m) => m.agent.id === urlMemberId) ?? null)
		: null;
	const effectiveAgentId =
		focusedMember && focusedMember.session_id
			? focusedMember.agent.id
			: (urlAgentId ?? null);
	const effectiveSessionId =
		focusedMember && focusedMember.session_id
			? focusedMember.session_id
			: currentView
				? (urlSessionId ?? null)
				: null;

	// Remember where the user was, so coming back to a bare `/chat` —
	// from another page, or from a new tab — reopens it instead of
	// making them pick the same pair again. Space sessions are skipped:
	// they belong to the spaces page.
	useEffect(() => {
		if (!urlAgentId || !urlSessionId) return;
		if (!visibleSessions.some((v) => v.session.id === urlSessionId)) return;
		localStorage.setItem(LAST_AGENT_KEY, urlAgentId);
		localStorage.setItem(LAST_SESSION_KEY, urlSessionId);
	}, [urlAgentId, urlSessionId, visibleSessions]);

	// Redirect: URL is missing an agent → reopen the last one viewed,
	// falling back to the first, and rewrite the URL in-place (replace
	// so we don't pollute history).
	useEffect(() => {
		if (urlAgentId || agents.length === 0) return;
		const remembered = localStorage.getItem(LAST_AGENT_KEY);
		const agent = agents.find((a) => a.id === remembered) ?? agents[0];
		navigate(`/chat/${agent.id}`, { replace: true });
	}, [agents, urlAgentId, navigate]);

	// Redirect: URL has an agent but no session, or its sessionId no
	// longer exists for this agent → reopen the last session viewed
	// under *this* agent, falling back to the first temporary session.
	useEffect(() => {
		// Until the space list resolves, `visibleSessions` only holds
		// temporary sessions; don't fall back to one and strand a deep link
		// that actually points at a space session.
		if (!spacesReady) return;
		if (!urlAgentId || urlSessionIsSpace || visibleSessions.length === 0) return;
		const matches =
			urlSessionId && visibleSessions.some((v) => v.session.id === urlSessionId);
		if (matches) return;
		const remembered =
			localStorage.getItem(LAST_AGENT_KEY) === urlAgentId
				? localStorage.getItem(LAST_SESSION_KEY)
				: null;
		const view =
			visibleSessions.find((v) => v.session.id === remembered) ??
			visibleSessions[0];
		navigate(`/chat/${urlAgentId}/${view.session.id}`, { replace: true });
	}, [
		spacesReady,
		urlAgentId,
		urlSessionId,
		urlSessionIsSpace,
		visibleSessions,
		navigate,
	]);

	/**
	 * Ask the platform to create a temporary session from the admin
	 * preset. The server owns the model, MCP, skill, knowledge and voice
	 * config; the user only starts a conversation.
	 */
	const handleCreateSession = async () => {
		if (!urlAgentId) return;
		try {
			const res = await createPlatformSession(urlAgentId);
			// The platform endpoint is not backed by `useSessions().create`,
			// so refresh the shared cache before navigating. Otherwise the
			// redirect effect above doesn't see the new id in `sessions` and
			// bounces the URL back to the previous session.
			await Promise.all([refetchSessions(), refetchSpaces()]);
			navigate(`/chat/${urlAgentId}/${res.session_id}`);
		} catch (error) {
			// `client` already toasts the backend detail (including the
			// "未配置默认模型" 409); nothing else to do here.
			console.error(error);
		}
	};

	const handleDeleteSession = async (sessionId: string) => {
		await removeSession(sessionId);
		// Session counts and auto-created spaces are derived server-side,
		// so refresh the space list to keep badges accurate.
		await refetchSpaces();
		if (urlAgentId) clearClientExternalToolSelection(urlAgentId, sessionId);
		// If we just removed the session the URL is pointing at, fall
		// back to the parent /chat/:agentId path; the redirect effect
		// will then pick the next available session.
		if (sessionId === urlSessionId && urlAgentId) {
			navigate(`/chat/${urlAgentId}`, { replace: true });
		}
	};

	const sessionActions = useSessionActions({
		onRename: async (session, name) => {
			await updateSession(session.id, { name });
		},
		onDelete: async (session) => {
			await handleDeleteSession(session.id);
		},
	});

	return (
		<div className="flex h-full w-full p-2 gap-2">
			{/*
			 * Desktop stays `collapsible="none"` so the session list sits in
			 * normal flow beside the app rail (AppSidebar). Mobile switches to
			 * `offcanvas`, which makes shadcn's Sidebar render its Sheet overlay
			 * (the drawer we want) — instead of the desktop `fixed left-0`
			 * container, which would otherwise cover the app rail.
			 */}
			<Sidebar collapsible={isMobile ? 'offcanvas' : 'none'} className="rounded-[22px]">
				{/* Scrolling moves down to the session list below, so the
				    agent picker and the new-session button stay put. */}
				<SidebarContent className="my-2 overflow-hidden">
					<SidebarGroup className="px-2 py-0">
						<SidebarGroupLabel className="justify-between">
							{t('common.agent')}
						</SidebarGroupLabel>
						<SidebarGroupContent className="flex items-center">
							<AgentSelect
								className="flex-1 min-w-0"
								agents={agents}
								value={urlAgentId ?? null}
								onChange={(id) => navigate(`/chat/${id}`)}
								variant="ghost"
								size="default"
							/>
						</SidebarGroupContent>
					</SidebarGroup>
					<SidebarGroup className="mt-5 min-h-0 flex-1 px-2 py-0">
						<SidebarGroupLabel className="justify-between">
							{t('chat.session.label')}
							<span className="text-[10px] text-text-data font-mono">
								{visibleSessions.length}
							</span>
						</SidebarGroupLabel>
						<SidebarGroupContent className="flex min-h-0 flex-1 flex-col">
							<SidebarMenu className="mb-2">
								<Button
									id="tour-create-session"
									onClick={() => void handleCreateSession()}
								>
									<Plus />
									{t('chat.newSession')}
								</Button>
							</SidebarMenu>
							<div className="no-scrollbar min-h-0 flex-1 overflow-y-auto">
								{spacesError && (
									<Alert variant="destructive" className="mb-2">
										<CircleAlert />
										<AlertTitle>{t('chat.space.loadFailed')}</AlertTitle>
										<AlertDescription className="line-clamp-2">
											{spacesError.message}
										</AlertDescription>
										<AlertAction>
											<Button size="sm" variant="outline" onClick={() => void refetchSpaces()}>
												{t('error.retry')}
											</Button>
										</AlertAction>
									</Alert>
								)}
								{spacesLoading ? (
									<div className="space-y-2">
										<SidebarMenuSkeleton />
										<SidebarMenuSkeleton />
										<SidebarMenuSkeleton />
									</div>
								) : visibleSessions.length === 0 ? (
									<Empty className="border-none py-4 min-h-50">
										<EmptyHeader>
											<EmptyMedia variant="icon">
												<MessageSquareDashed />
											</EmptyMedia>
											<EmptyTitle>{t('chat.session.emptyTitle')}</EmptyTitle>
											<EmptyDescription>
												{t('chat.session.emptyHasAgent')}
											</EmptyDescription>
										</EmptyHeader>
									</Empty>
								) : (
									<SidebarMenu>
										{temporary.length > 0 && (
											<SessionGroup
												label={t('chat.space.temporary')}
												views={temporary}
												activeSessionId={urlSessionId ?? null}
												showSourceIcons={showSourceIcons}
												badgePattern="HH:mm"
												onOpenSession={(session) => {
													navigate(`/chat/${urlAgentId}/${session.id}`);
													setOpenMobile(false);
												}}
												onRenameSession={sessionActions.openRename}
												onDeleteSession={sessionActions.openDelete}
											/>
										)}
										{legacy.length > 0 && (
											<SessionGroup
												label={t('chat.space.legacy')}
												views={legacy}
												activeSessionId={urlSessionId ?? null}
												showSourceIcons={showSourceIcons}
												badgePattern="MMM dd"
												onOpenSession={(session) => {
													navigate(`/chat/${urlAgentId}/${session.id}`);
													setOpenMobile(false);
												}}
												onRenameSession={sessionActions.openRename}
												onDeleteSession={sessionActions.openDelete}
											/>
										)}
									</SidebarMenu>
								)}
							</div>
						</SidebarGroupContent>
					</SidebarGroup>
				</SidebarContent>
			</Sidebar>
			<div className="flex flex-1 min-w-0">
				<ChatViewport
					agentId={effectiveAgentId}
					sessionId={effectiveSessionId}
					onSessionsChanged={refetchSessions}
				/>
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
			<ChatTourController
				agentsCount={agents.length}
				sessionsCount={visibleSessions.length}
				onEnsureSidebarOpen={() => {
					setOpen(true);
					setOpenMobile(true);
				}}
			/>
		</div>
	);
};

export const ChatPage = () => (
	<AudioProvider>
		<SidebarProvider defaultOpen>
			<ChatPageInner />
		</SidebarProvider>
	</AudioProvider>
);
