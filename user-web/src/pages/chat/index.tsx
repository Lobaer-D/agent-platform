import { ChevronDown, MessageSquareDashed, Plus } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';

import { ChatViewport } from './ChatViewport';
import type { SessionRecord } from '@/api';
import { getUserId } from '@/api/client';
import { createPlatformSession, type Space } from '@/api/platform';
import { DeleteDialog } from '@/components/dialog/DeleteDialog';
import { RenameSessionDialog } from '@/components/dialog/RenameSessionDialog';
import { SpaceNameDialog } from '@/components/dialog/SpaceNameDialog';
import { AgentSelect } from '@/components/select/AgentSelect';
import { SpaceList } from '@/components/space/SpaceList';
import { ChatTourController } from '@/components/tour/ChatTourController';
import { Button } from '@/components/ui/button';
import {
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Empty, EmptyHeader, EmptyTitle, EmptyMedia } from '@/components/ui/empty';
import {
	Sidebar,
	SidebarContent,
	SidebarGroup,
	SidebarGroupContent,
	SidebarGroupLabel,
	SidebarMenu,
	SidebarProvider,
	useSidebar,
} from '@/components/ui/sidebar';
import { AudioProvider } from '@/context/AudioContext';
import { useAgents } from '@/hooks/useAgents';
import { useSessions } from '@/hooks/useSessions';
import { useSpaces } from '@/hooks/useSpaces';
import { useTranslation } from '@/i18n/useI18n.ts';
import { clearClientExternalToolSelection } from '@/lib/client-external-tool-store';

/**
 * The chat page's outer shell. Responsibilities split cleanly:
 *
 * - **This component** owns *which* `(agent, session)` is being
 *   viewed. The URL is the single source of truth: every selection
 *   (agent dropdown, session row, team member, new session) is a
 *   ``navigate(...)`` call. State is derived from ``useParams``,
 *   never duplicated in React state. Renders the main left sidebar
 *   (agent picker + session list + create/rename/delete actions) and
 *   computes the ``effective`` ids to feed the chat viewport.
 * - **`ChatViewport`** owns *what* to render for that pair: messages,
 *   model selector, permission mode, workspace drawer, team sidebar.
 *
 * Splitting along this seam means switching between the leader's
 * session and a focused team member is just a prop change for the
 * viewport — the leader's session list stays anchored in this outer
 * sidebar. Driving everything off URL also gets us browser back /
 * forward, shareable links, and refresh-preserving state for free.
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
		refetch: refetchSpaces,
		create: createSpace,
		rename: renameSpace,
		remove: removeSpace,
	} = useSpaces(urlAgentId ?? null);

	const [selectedSpaceId, setSelectedSpaceId] = useState<string | null>(null);
	const [renameSpaceTarget, setRenameSpaceTarget] = useState<Space | null>(null);
	const [deleteSpaceTarget, setDeleteSpaceTarget] = useState<Space | null>(null);

	const { isMobile, setOpen, setOpenMobile } = useSidebar();
	const [renameOpen, setRenameOpen] = useState(false);
	const [renameSession, setRenameSession] = useState<SessionRecord | null>(null);
	const [deleteSessionOpen, setDeleteSessionOpen] = useState(false);
	const [sessionToDelete, setSessionToDelete] = useState<SessionRecord | null>(null);

	const currentView = sessions.find((v) => v.session.id === urlSessionId) ?? null;
	// Show a per-origin icon only when sessions actually mix sources —
	// a uniform list needs no disambiguation.
	const showSourceIcons = new Set(sessions.map((v) => v.session.origin.type)).size > 1;

	// "Inner focus" — when the URL carries a third `:memberId` segment
	// the user is drilling into a team member's chat. The main sidebar
	// stays anchored on the outer (leader) session; only the chat
	// viewport follows this inner focus. When `urlMemberId` is
	// undefined or doesn't resolve to a known team member, the inner
	// focus collapses back to the outer (leader) session.
	const focusedMember = urlMemberId
		? (currentView?.team?.members.find((m) => m.agent.id === urlMemberId) ?? null)
		: null;
	const effectiveAgentId =
		focusedMember && focusedMember.session_id ? focusedMember.agent.id : (urlAgentId ?? null);
	const effectiveSessionId =
		focusedMember && focusedMember.session_id
			? focusedMember.session_id
			: currentView
				? (urlSessionId ?? null)
				: null;

	// Remember where the user was, so coming back to a bare `/chat` —
	// from another page, or from a new tab — reopens it instead of
	// making them pick the same pair again.
	useEffect(() => {
		if (!urlAgentId || !urlSessionId) return;
		localStorage.setItem(LAST_AGENT_KEY, urlAgentId);
		localStorage.setItem(LAST_SESSION_KEY, urlSessionId);
	}, [urlAgentId, urlSessionId]);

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
	// under *this* agent, falling back to the first available one.
	useEffect(() => {
		if (!urlAgentId || sessions.length === 0) return;
		const matches = urlSessionId && sessions.some((v) => v.session.id === urlSessionId);
		if (matches) return;
		const remembered =
			localStorage.getItem(LAST_AGENT_KEY) === urlAgentId
				? localStorage.getItem(LAST_SESSION_KEY)
				: null;
		const view = sessions.find((v) => v.session.id === remembered) ?? sessions[0];
		navigate(`/chat/${urlAgentId}/${view.session.id}`, { replace: true });
	}, [urlAgentId, urlSessionId, sessions, navigate]);

	// Space selection is remembered per (user, agent) so switching
	// agents doesn't leak a space id from a different agent.
	const spaceKey = urlAgentId ? `chat_space_${getUserId()}_${urlAgentId}` : null;

	useEffect(() => {
		if (!spaceKey) return;
		setSelectedSpaceId(localStorage.getItem(spaceKey));
	}, [spaceKey]);

	// Opening a session that belongs to a space makes that space the
	// current selection, keeping "new session" consistent with what the
	// user is looking at.
	useEffect(() => {
		if (!urlSessionId) return;
		const workspaceId = sessions.find((v) => v.session.id === urlSessionId)
			?.session.config.workspace_id;
		if (workspaceId && spaces.some((space) => space.id === workspaceId)) {
			setSelectedSpaceId(workspaceId);
			if (spaceKey) localStorage.setItem(spaceKey, workspaceId);
		}
	}, [urlSessionId, sessions, spaces, spaceKey]);

	// The persisted space may have been deleted or may belong to another
	// agent; once spaces load, drop a selection that no longer exists so
	// "new session" doesn't 404 against a stale id.
	useEffect(() => {
		if (spacesLoading || !selectedSpaceId) return;
		if (spaces.some((space) => space.id === selectedSpaceId)) return;
		setSelectedSpaceId(null);
		if (spaceKey) localStorage.removeItem(spaceKey);
	}, [spacesLoading, spaces, selectedSpaceId, spaceKey]);

	/**
	 * Ask the platform to create a session from the admin preset. The
	 * server owns the model, MCP, skill, knowledge and voice config;
	 * the user only starts a conversation.
	 */
	const handleCreateSession = async (spaceId?: string) => {
		if (!urlAgentId) return;
		try {
			const res = await createPlatformSession(urlAgentId, spaceId);
			// The platform endpoint is not backed by `useSessions().create`,
			// so refresh the shared cache before navigating. Otherwise the
			// redirect effect above doesn't see the new id in `sessions` and
			// bounces the URL back to the previous session. Refresh spaces
			// first too, so selecting the returned (possibly new temporary)
			// space isn't immediately discarded by the stale-selection guard.
			await Promise.all([refetchSessions(), refetchSpaces()]);
			// Temporary sessions have no space; keep the current selection so
			// the main "new session" button still targets the chosen space.
			if (res.space_id) {
				setSelectedSpaceId(res.space_id);
				if (spaceKey) localStorage.setItem(spaceKey, res.space_id);
			}
			navigate(`/chat/${urlAgentId}/${res.session_id}`);
		} catch (error) {
			// `client` already toasts the backend detail (including the
			// "未配置默认模型" 409); nothing else to do here.
			console.error(error);
		}
	};

	const handleCreateSpace = async () => {
		if (!urlAgentId) return;
		try {
			const space = await createSpace();
			// Mirror the session handler: refresh spaces before selecting so
			// the stale-selection guard sees the new space.
			await refetchSpaces();
			setSelectedSpaceId(space.id);
			if (spaceKey) localStorage.setItem(spaceKey, space.id);
		} catch (error) {
			console.error(error);
			return;
		}
	};

	const handleRenameSpace = async (name: string) => {
		if (!renameSpaceTarget) return;
		try {
			await renameSpace(renameSpaceTarget.id, name);
			await refetchSpaces();
		} catch (error) {
			console.error(error);
			return;
		}
	};

	const handleDeleteSpace = async () => {
		if (!deleteSpaceTarget) return;
		try {
			await removeSpace(deleteSpaceTarget.id);
		} catch {
			// The client already toasted the 409 reason; the dialog
			// will still close because `DeleteDialog` resolves after
			// `onConfirm` returns.
			return;
		}
		if (selectedSpaceId === deleteSpaceTarget.id) {
			setSelectedSpaceId(null);
			if (spaceKey) localStorage.removeItem(spaceKey);
		}
		await refetchSpaces();
	};

	const handleSelectSpace = (spaceId: string) => {
		setSelectedSpaceId(spaceId);
		if (spaceKey) localStorage.setItem(spaceKey, spaceId);
	};

	const handleDeleteSession = async (sessionId: string) => {
		await removeSession(sessionId);
		// Session counts and auto-created spaces are derived server-side,
		// so refresh the space list to keep badges accurate and let the
		// backend lazily clean up now-empty temporary spaces.
		await refetchSpaces();
		if (urlAgentId) clearClientExternalToolSelection(urlAgentId, sessionId);
		// If we just removed the session the URL is pointing at, fall
		// back to the parent /chat/:agentId path; the redirect effect
		// will then pick the next available session.
		if (sessionId === urlSessionId && urlAgentId) {
			navigate(`/chat/${urlAgentId}`, { replace: true });
		}
	};

	const requestDeleteSession = (session: SessionRecord) => {
		setSessionToDelete(session);
		setDeleteSessionOpen(true);
	};

	const handleRenameConfirm = async (name: string) => {
		if (!renameSession) return;
		await updateSession(renameSession.id, { name });
	};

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
							{t('chat.space.label')}
							<span className="text-[10px] text-text-data font-mono">
								{spaces.length}
							</span>
						</SidebarGroupLabel>
						<SidebarGroupContent className="flex min-h-0 flex-1 flex-col">
							<SidebarMenu className="mb-2 flex flex-col gap-2">
								<div className="flex gap-2">
									<Button
										id="tour-create-session"
										className="flex-1"
										onClick={() =>
											void handleCreateSession(selectedSpaceId ?? undefined)
										}
									>
										<Plus />
										{t('chat.newSession')}
									</Button>
									<DropdownMenu>
										<DropdownMenuTrigger asChild>
											<Button
												variant="outline"
												size="icon"
												aria-label={t('chat.space.newTemporarySession')}
											>
												<ChevronDown />
											</Button>
										</DropdownMenuTrigger>
										<DropdownMenuContent align="end">
											<DropdownMenuItem
												onClick={() => void handleCreateSession(undefined)}
											>
												<Plus />
												{t('chat.space.newTemporarySession')}
											</DropdownMenuItem>
										</DropdownMenuContent>
									</DropdownMenu>
								</div>
								<Button
									variant="outline"
									onClick={() => void handleCreateSpace()}
								>
									<Plus />
									{t('chat.space.newSpace')}
								</Button>
							</SidebarMenu>
							<div className="no-scrollbar min-h-0 flex-1 overflow-y-auto">
								{spaces.length === 0 && sessions.length === 0 ? (
									<Empty className="border-none py-4 min-h-50">
										<EmptyHeader>
											<EmptyMedia variant="icon">
												<MessageSquareDashed />
											</EmptyMedia>
											<EmptyTitle>{t('chat.space.empty')}</EmptyTitle>
										</EmptyHeader>
									</Empty>
								) : (
									<SidebarMenu>
										<SpaceList
											spaces={spaces}
											sessions={sessions}
											activeSessionId={urlSessionId ?? null}
											selectedSpaceId={selectedSpaceId}
											showSourceIcons={showSourceIcons}
											onSelectSpace={handleSelectSpace}
											onOpenSession={(session) => {
												navigate(`/chat/${urlAgentId}/${session.id}`);
												setOpenMobile(false);
											}}
											onNewSession={(spaceId) =>
												void handleCreateSession(spaceId)
											}
											onRenameSpace={(space) => setRenameSpaceTarget(space)}
											onDeleteSpace={(space) => setDeleteSpaceTarget(space)}
											onRenameSession={(session) => {
												setRenameSession(session);
												setRenameOpen(true);
											}}
											onDeleteSession={(session) =>
												requestDeleteSession(session)
											}
										/>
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
				open={renameOpen}
				onOpenChange={setRenameOpen}
				currentName={renameSession?.config.name ?? renameSession?.id ?? ''}
				onConfirm={handleRenameConfirm}
			/>
			<DeleteDialog
				open={deleteSessionOpen}
				onOpenChange={setDeleteSessionOpen}
				title={t('common.deleteTitle', {
					entity: t('dialog-session-delete.entity'),
					name: (() => {
						const raw = sessionToDelete?.config.name || sessionToDelete?.id || '';
						return raw.length > 30 ? `${raw.slice(0, 30)}…` : raw;
					})(),
				})}
				description={t('common.deleteDescription')}
				confirmLabel={t('dialog-session-delete.confirm')}
				onConfirm={async () => {
					if (sessionToDelete) {
						await handleDeleteSession(sessionToDelete.id);
					}
				}}
			/>
			<ChatTourController
				agentsCount={agents.length}
				sessionsCount={sessions.length}
				onEnsureSidebarOpen={() => {
					setOpen(true);
					setOpenMobile(true);
				}}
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

export const ChatPage = () => (
	<AudioProvider>
		<SidebarProvider defaultOpen>
			<ChatPageInner />
		</SidebarProvider>
	</AudioProvider>
);
