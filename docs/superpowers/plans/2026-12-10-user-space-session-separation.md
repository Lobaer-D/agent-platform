# 用户端空间会话与临时会话分离 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在用户端把空间会话与临时会话拆成两个入口：图标栏新增「空间」，聊天页只保留临时/历史会话，空间页用两级左侧栏管理空间内会话。

**Architecture:** 新增 `/spaces/:agentId?/:spaceId?/:sessionId?` 路由和 `SpacesPage`，复用现有 `ChatViewport`；聊天页删除空间相关 UI 并只渲染临时/历史会话。共享的会话分组、分组组件和会话操作 hook 抽到独立文件，两个页面共用。后端与数据模型不变。

**Tech Stack:** React 19、TypeScript、react-router-dom 7、TanStack Query、shadcn/ui（`components/ui/*`）、lucide-react、i18next。

## Global Constraints

- 只改 `user-web/`，不改后端、API 客户端或数据库。
- URL 是导航状态的唯一事实来源；选择空间/会话一律 `navigate(...)`，不复制到 React state。
- 必须同时补 `zh.json` 与 `en.json` 文案，key 保持一致。
- 复用现有 UI 原语与样式；不新增依赖。
- 代码风格：tab 缩进、单引号、分号、`@/` 路径别名。
- `cd user-web && npm run build`（`tsc -b && vite build`）必须通过。
- `cd user-web && npm run lint` 必须 0 error；允许现有 warning（基线 19 个 warning）。
- 手动验收需要后端与前端服务；若环境未启动，记录为未验证，不得声称已验证。

---

### Task 1: 抽取会话分组与会话操作共享单元

**Files:**
- Create: `user-web/src/lib/session-groups.ts`
- Create: `user-web/src/components/session/SessionGroup.tsx`
- Create: `user-web/src/hooks/useSessionActions.ts`

**Interfaces:**
- Consumes: `SessionView`、`SessionRecord`（`@/api`）；`Space`、`isTemporaryWorkspaceId`（`@/api/platform`）。
- Produces:
  - `groupSessions(spaces: Space[], sessions: SessionView[]): SessionGroups`，其中 `SessionGroups = { bySpace: Map<string, SessionView[]>; temporary: SessionView[]; legacy: SessionView[] }`。
  - `SessionGroup` 组件，props 为 `{ label, views, activeSessionId, showSourceIcons, badgePattern, onOpenSession, onRenameSession, onDeleteSession }`。
  - `useSessionActions({ onRename, onDelete })`，返回 `{ renameTarget, deleteTarget, openRename, openDelete, closeRename, closeDelete, confirmRename, confirmDelete }`。

- [ ] **Step 1: 创建 `session-groups.ts`**

```ts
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
```

- [ ] **Step 2: 创建 `SessionGroup.tsx`**

```tsx
import { ChevronRight } from 'lucide-react';

import type { SessionRecord, SessionView } from '@/api';
import { SessionRow } from '@/components/session/SessionRow';
import {
	Collapsible,
	CollapsibleContent,
	CollapsibleTrigger,
} from '@/components/ui/collapsible';
import {
	SidebarMenu,
	SidebarMenuBadge,
	SidebarMenuButton,
	SidebarMenuItem,
} from '@/components/ui/sidebar';
import { formatBeijing } from '@/lib/time';

interface Props {
	label: string;
	views: SessionView[];
	activeSessionId: string | null;
	showSourceIcons: boolean;
	badgePattern: string;
	onOpenSession: (session: SessionRecord) => void;
	onRenameSession: (session: SessionRecord) => void;
	onDeleteSession: (session: SessionRecord) => void;
}

/** A collapsible group of sessions that don't belong to a visible space. */
export function SessionGroup({
	label,
	views,
	activeSessionId,
	showSourceIcons,
	badgePattern,
	onOpenSession,
	onRenameSession,
	onDeleteSession,
}: Props) {
	return (
		<Collapsible asChild defaultOpen>
			<SidebarMenuItem>
				<CollapsibleTrigger asChild>
					<SidebarMenuButton>
						<ChevronRight />
						<span className="truncate">{label}</span>
					</SidebarMenuButton>
				</CollapsibleTrigger>
				<SidebarMenuBadge>{views.length}</SidebarMenuBadge>
				<CollapsibleContent>
					<SidebarMenu className="pl-4">
						{views.map((view) => (
							<SessionRow
								key={view.session.id}
								session={view.session}
								active={activeSessionId === view.session.id}
								showSourceIcon={showSourceIcons}
								badgeText={formatBeijing(view.session.created_at, badgePattern)}
								onOpen={() => onOpenSession(view.session)}
								onRename={() => onRenameSession(view.session)}
								onDelete={() => onDeleteSession(view.session)}
							/>
						))}
					</SidebarMenu>
				</CollapsibleContent>
			</SidebarMenuItem>
		</Collapsible>
	);
}
```

- [ ] **Step 3: 创建 `useSessionActions.ts`**

```ts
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
```

- [ ] **Step 4: 构建与 lint**

Run:
```bash
cd user-web && npm run build
cd user-web && npm run lint
```
Expected: build 通过；lint 0 error（warning 可与基线一致）。

- [ ] **Step 5: 提交**

```bash
git add user-web/src/lib/session-groups.ts user-web/src/components/session/SessionGroup.tsx user-web/src/hooks/useSessionActions.ts
git commit -m "refactor(user-web): extract session grouping and actions"
```

---

### Task 2: 聊天页只保留临时/历史会话

**Files:**
- Modify: `user-web/src/pages/chat/index.tsx`（整体替换）

**Interfaces:**
- Consumes: Task 1 的 `groupSessions`、`SessionGroup`、`useSessionActions`；`createPlatformSession(agentId)`；`clearClientExternalToolSelection(agentId, sessionId)`。
- Produces: 聊天页只渲染临时/历史会话；访问属于空间会话的旧链接时重定向到 `/spaces/:agentId/:spaceId/:sessionId`。

- [ ] **Step 1: 用以下内容整体替换 `pages/chat/index.tsx`**

```tsx
import { MessageSquareDashed, Plus } from 'lucide-react';
import { useEffect, useMemo } from 'react';
import { useNavigate, useParams } from 'react-router-dom';

import { ChatViewport } from './ChatViewport';
import { createPlatformSession } from '@/api/platform';
import { DeleteDialog } from '@/components/dialog/DeleteDialog';
import { RenameSessionDialog } from '@/components/dialog/RenameSessionDialog';
import { AgentSelect } from '@/components/select/AgentSelect';
import { SessionGroup } from '@/components/session/SessionGroup';
import { ChatTourController } from '@/components/tour/ChatTourController';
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
		refetch: refetchSpaces,
	} = useSpaces(urlAgentId ?? null);

	const { isMobile, setOpen, setOpenMobile } = useSidebar();

	const spaceIds = useMemo(() => new Set(spaces.map((space) => space.id)), [spaces]);
	// Space-owned sessions belong to the spaces page. Keep fetching spaces
	// here only to filter them out of the chat list.
	const visibleSessions = useMemo(
		() =>
			sessions.filter(
				(view) => !spaceIds.has(view.session.config.workspace_id ?? ''),
			),
		[sessions, spaceIds],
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
	}, [urlAgentId, urlSessionId, urlSessionIsSpace, visibleSessions, navigate]);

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
								{visibleSessions.length === 0 ? (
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
```

- [ ] **Step 2: 构建与 lint**

Run:
```bash
cd user-web && npm run build
cd user-web && npm run lint
```
Expected: build 通过；lint 0 error。

- [ ] **Step 3: 手动冒烟（若服务可用）**

1. `/chat` 侧栏只出现临时会话与历史会话。
2. 新建会话仍创建临时会话。
3. 访问 `/chat/:agentId/:spaceSessionId` 会被重定向到 `/spaces/...`。

- [ ] **Step 4: 提交**

```bash
git add user-web/src/pages/chat/index.tsx
git commit -m "feat(user-web): limit chat page to temporary sessions"
```

---

### Task 3: 空间页左侧栏（两级）

**Files:**
- Create: `user-web/src/components/space/SpaceSidebar.tsx`

**Interfaces:**
- Consumes: `Space`、`SessionView`、`AgentSelect`、`SessionRow`、Task 1 的 `SessionGroup`（本任务不直接用，但同属共享层）。
- Produces: `SpaceSidebar` 组件，props 如下：

```ts
interface Props {
	agents: AgentView[];
	agentId: string | null;
	onSelectAgent: (agentId: string) => void;
	spaces: Space[];
	spacesLoading: boolean;
	spacesError: Error | null;
	onRetrySpaces: () => void;
	spaceId: string | null;
	spaceSessions: SessionView[];
	sessionsLoading: boolean;
	sessionsError: Error | null;
	onRetrySessions: () => void;
	activeSessionId: string | null;
	showSourceIcons: boolean;
	onSelectSpace: (space: Space) => void;
	onBack: () => void;
	onCreateSpace: () => void;
	onCreateSession: () => void;
	onRenameSpace: (space: Space) => void;
	onDeleteSpace: (space: Space) => void;
	onOpenSession: (session: SessionRecord) => void;
	onRenameSession: (session: SessionRecord) => void;
	onDeleteSession: (session: SessionRecord) => void;
}
```

- [ ] **Step 1: 创建 `SpaceSidebar.tsx`**

```tsx
import {
	ChevronLeft,
	CircleAlert,
	Ellipsis,
	Pencil,
	Plus,
	Trash2,
} from 'lucide-react';

import type { AgentView, SessionRecord, SessionView } from '@/api';
import type { Space } from '@/api/platform';
import { AgentSelect } from '@/components/select/AgentSelect';
import { SessionRow } from '@/components/session/SessionRow';
import { Alert, AlertAction, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import {
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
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
	SidebarMenuAction,
	SidebarMenuBadge,
	SidebarMenuButton,
	SidebarMenuItem,
	SidebarMenuSkeleton,
	useSidebar,
} from '@/components/ui/sidebar';
import { useTranslation } from '@/i18n/useI18n';
import { formatBeijing } from '@/lib/time';

interface Props {
	agents: AgentView[];
	agentId: string | null;
	onSelectAgent: (agentId: string) => void;
	spaces: Space[];
	spacesLoading: boolean;
	spacesError: Error | null;
	onRetrySpaces: () => void;
	spaceId: string | null;
	spaceSessions: SessionView[];
	sessionsLoading: boolean;
	sessionsError: Error | null;
	onRetrySessions: () => void;
	activeSessionId: string | null;
	showSourceIcons: boolean;
	onSelectSpace: (space: Space) => void;
	onBack: () => void;
	onCreateSpace: () => void;
	onCreateSession: () => void;
	onRenameSpace: (space: Space) => void;
	onDeleteSpace: (space: Space) => void;
	onOpenSession: (session: SessionRecord) => void;
	onRenameSession: (session: SessionRecord) => void;
	onDeleteSession: (session: SessionRecord) => void;
}

function LoadError({
	title,
	message,
	onRetry,
}: {
	title: string;
	message: string;
	onRetry: () => void;
}) {
	const { t } = useTranslation();
	return (
		<Alert variant="destructive" className="mb-2">
			<CircleAlert />
			<AlertTitle>{title}</AlertTitle>
			<AlertDescription className="line-clamp-2">{message}</AlertDescription>
			<AlertAction>
				<Button size="sm" variant="outline" onClick={onRetry}>
					{t('error.retry')}
				</Button>
			</AlertAction>
		</Alert>
	);
}

function LoadingRows() {
	return (
		<>
			<SidebarMenuSkeleton />
			<SidebarMenuSkeleton />
			<SidebarMenuSkeleton />
		</>
	);
}

export function SpaceSidebar({
	agents,
	agentId,
	onSelectAgent,
	spaces,
	spacesLoading,
	spacesError,
	onRetrySpaces,
	spaceId,
	spaceSessions,
	sessionsLoading,
	sessionsError,
	onRetrySessions,
	activeSessionId,
	showSourceIcons,
	onSelectSpace,
	onBack,
	onCreateSpace,
	onCreateSession,
	onRenameSpace,
	onDeleteSpace,
	onOpenSession,
	onRenameSession,
	onDeleteSession,
}: Props) {
	const { t } = useTranslation();
	const { isMobile } = useSidebar();
	const space = spaceId ? (spaces.find((item) => item.id === spaceId) ?? null) : null;

	return (
		<Sidebar collapsible={isMobile ? 'offcanvas' : 'none'} className="rounded-[22px]">
			<SidebarContent className="my-2 overflow-hidden">
				{space ? (
					<>
						<SidebarGroup className="px-2 py-0">
							<SidebarGroupContent>
								<div className="flex items-center gap-1">
									<Button
										variant="ghost"
										size="icon"
										aria-label={t('chat.space.back')}
										onClick={onBack}
									>
										<ChevronLeft />
									</Button>
									<span className="min-w-0 flex-1 truncate font-medium">
										{space.name}
									</span>
									<DropdownMenu>
										<DropdownMenuTrigger asChild>
											<Button
												variant="ghost"
												size="icon"
												aria-label={t('chat.space.label')}
											>
												<Ellipsis />
											</Button>
										</DropdownMenuTrigger>
										<DropdownMenuContent className="w-auto" align="end">
											<DropdownMenuItem onClick={() => onRenameSpace(space)}>
												<Pencil />
												{t('chat.space.renameTitle')}
											</DropdownMenuItem>
											<DropdownMenuItem
												variant="destructive"
												onClick={() => onDeleteSpace(space)}
											>
												<Trash2 />
												{t('chat.space.deleteTitle')}
											</DropdownMenuItem>
										</DropdownMenuContent>
									</DropdownMenu>
								</div>
							</SidebarGroupContent>
						</SidebarGroup>
						<SidebarGroup className="mt-3 min-h-0 flex-1 px-2 py-0">
							<SidebarGroupLabel className="justify-between">
								{t('chat.space.sessionsLabel')}
								<span className="text-[10px] text-text-data font-mono">
									{spaceSessions.length}
								</span>
							</SidebarGroupLabel>
							<SidebarGroupContent className="flex min-h-0 flex-1 flex-col">
								<SidebarMenu className="mb-2">
									<Button onClick={onCreateSession}>
										<Plus />
										{t('chat.space.newSession')}
									</Button>
								</SidebarMenu>
								<div className="no-scrollbar min-h-0 flex-1 overflow-y-auto">
									{sessionsError ? (
										<LoadError
											title={t('chat.space.sessionsLoadFailed')}
											message={sessionsError.message}
											onRetry={onRetrySessions}
										/>
									) : sessionsLoading ? (
										<LoadingRows />
									) : spaceSessions.length === 0 ? (
										<Empty className="border-none py-4 min-h-50">
											<EmptyHeader>
												<EmptyMedia variant="icon">
													<Plus />
												</EmptyMedia>
												<EmptyTitle>{t('chat.space.noSessions')}</EmptyTitle>
												<EmptyDescription>
													{t('chat.space.newSession')}
												</EmptyDescription>
											</EmptyHeader>
										</Empty>
									) : (
										<SidebarMenu>
											{spaceSessions.map((view) => (
												<SessionRow
													key={view.session.id}
													session={view.session}
													active={activeSessionId === view.session.id}
													showSourceIcon={showSourceIcons}
													badgeText={formatBeijing(
														view.session.created_at,
														'HH:mm',
													)}
													onOpen={() => onOpenSession(view.session)}
													onRename={() => onRenameSession(view.session)}
													onDelete={() => onDeleteSession(view.session)}
												/>
											))}
										</SidebarMenu>
									)}
								</div>
							</SidebarGroupContent>
						</SidebarGroup>
					</>
				) : (
					<>
						<SidebarGroup className="px-2 py-0">
							<SidebarGroupLabel className="justify-between">
								{t('chat.space.label')}
								<span className="text-[10px] text-text-data font-mono">
									{spaces.length}
								</span>
							</SidebarGroupLabel>
							<SidebarGroupContent className="flex items-center">
								<AgentSelect
									className="flex-1 min-w-0"
									agents={agents}
									value={agentId}
									onChange={onSelectAgent}
									variant="ghost"
									size="default"
								/>
							</SidebarGroupContent>
						</SidebarGroup>
						<SidebarGroup className="mt-5 min-h-0 flex-1 px-2 py-0">
							<SidebarGroupContent className="flex min-h-0 flex-1 flex-col">
								<SidebarMenu className="mb-2">
									<Button onClick={onCreateSpace}>
										<Plus />
										{t('chat.space.newSpace')}
									</Button>
								</SidebarMenu>
								<div className="no-scrollbar min-h-0 flex-1 overflow-y-auto">
									{spacesError ? (
										<LoadError
											title={t('chat.space.loadFailed')}
											message={spacesError.message}
											onRetry={onRetrySpaces}
										/>
									) : spacesLoading ? (
										<LoadingRows />
									) : spaces.length === 0 ? (
										<Empty className="border-none py-4 min-h-50">
											<EmptyHeader>
												<EmptyMedia variant="icon">
													<Plus />
												</EmptyMedia>
												<EmptyTitle>{t('chat.space.empty')}</EmptyTitle>
												<EmptyDescription>
													{t('chat.space.newSpace')}
												</EmptyDescription>
											</EmptyHeader>
										</Empty>
									) : (
										<SidebarMenu>
											{spaces.map((item) => (
												<SidebarMenuItem key={item.id}>
													<SidebarMenuButton onClick={() => onSelectSpace(item)}>
														<span className="truncate">{item.name}</span>
													</SidebarMenuButton>
													<SidebarMenuBadge className="max-md:hidden group-hover/menu-item:hidden group-has-focus-visible/menu-item:hidden text-text-tertiary! font-mono">
														{item.session_count}
													</SidebarMenuBadge>
													<DropdownMenu>
														<DropdownMenuTrigger asChild>
															<SidebarMenuAction className="md:opacity-0 group-hover/menu-item:opacity-100 group-has-focus-visible/menu-item:opacity-100 aria-expanded:opacity-100">
																<Ellipsis />
															</SidebarMenuAction>
														</DropdownMenuTrigger>
														<DropdownMenuContent className="w-auto" side="right" align="start">
															<DropdownMenuItem onClick={() => onRenameSpace(item)}>
																<Pencil />
																{t('session-menu.rename')}
															</DropdownMenuItem>
															<DropdownMenuItem
																variant="destructive"
																onClick={() => onDeleteSpace(item)}
															>
																<Trash2 />
																{t('session-menu.delete')}
															</DropdownMenuItem>
														</DropdownMenuContent>
													</DropdownMenu>
												</SidebarMenuItem>
											))}
										</SidebarMenu>
									)}
								</div>
							</SidebarGroupContent>
						</SidebarGroup>
					</>
				)}
			</SidebarContent>
		</Sidebar>
	);
}
```

> 一级页菜单只提供重命名/删除；「新建会话」只在二级页出现（进入空间时自动打开最近会话，直接新建会与该行为冲突）。`onCreateSession` 仅由二级页使用。

- [ ] **Step 2: 构建与 lint**

Run:
```bash
cd user-web && npm run build
cd user-web && npm run lint
```
Expected: build 通过；lint 0 error。

- [ ] **Step 3: 提交**

```bash
git add user-web/src/components/space/SpaceSidebar.tsx
git commit -m "feat(user-web): add two-level space sidebar"
```

---

### Task 4: SpacesPage 路由、重定向与操作

**Files:**
- Create: `user-web/src/pages/spaces/index.tsx`

**Interfaces:**
- Consumes: Task 3 的 `SpaceSidebar`；`ChatViewport`；`useAgents`、`useSessions`、`useSpaces`、`useSessionActions`；`createPlatformSession`、`createSpace`、`renameSpace`、`deleteSpace`。
- Produces: `SpacesPage` 组件，路由 `/spaces/:agentId?/:spaceId?/:sessionId?`。

- [ ] **Step 1: 创建 `pages/spaces/index.tsx`**

```tsx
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
import { SidebarProvider, useSidebar } from '@/components/ui/sidebar';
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
		}
	}, [
		urlAgentId,
		urlSpaceId,
		urlSessionId,
		spaceSessions,
		sessionsLoading,
		navigate,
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
					<Empty className="m-auto border-none">
						<EmptyHeader>
							<EmptyMedia variant="icon">
								<Boxes />
							</EmptyMedia>
							<EmptyTitle>{t('chat.space.selectSpace')}</EmptyTitle>
							<EmptyDescription>{t('chat.space.newSpace')}</EmptyDescription>
						</EmptyHeader>
					</Empty>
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
```

- [ ] **Step 2: 构建与 lint**

Run:
```bash
cd user-web && npm run build
cd user-web && npm run lint
```
Expected: build 通过；lint 0 error。

- [ ] **Step 3: 提交**

```bash
git add user-web/src/pages/spaces/index.tsx
git commit -m "feat(user-web): add spaces page with two-level navigation"
```

---

### Task 5: 路由、图标栏、文案与清理

**Files:**
- Modify: `user-web/src/App.tsx`
- Modify: `user-web/src/components/layout/AppSidebar.tsx`
- Modify: `user-web/src/i18n/locales/zh.json`
- Modify: `user-web/src/i18n/locales/en.json`
- Delete: `user-web/src/components/space/SpaceList.tsx`

**Interfaces:**
- Consumes: Task 4 的 `SpacesPage`。
- Produces: `/spaces` 入口可从图标栏进入；中英文文案齐全；旧 `SpaceList` 不再存在。

- [ ] **Step 1: 注册路由**

`App.tsx` 增加导入：

```tsx
import { SpacesPage } from '@/pages/spaces';
```

在 `/chat/...` 路由后增加：

```tsx
{
	path: '/spaces/:agentId?/:spaceId?/:sessionId?',
	element: <SpacesPage />,
},
```

- [ ] **Step 2: 图标栏增加「空间」入口**

`AppSidebar.tsx` 改为：

```tsx
import { BotMessageSquare, Boxes, LogOut } from 'lucide-react';
import { useLocation, useNavigate } from 'react-router-dom';

import { TOKEN_KEY, USER_KEY } from '@/api/client';
import {
	Sidebar,
	SidebarContent,
	SidebarFooter,
	SidebarGroup,
	SidebarGroupContent,
	SidebarHeader,
	SidebarMenu,
	SidebarMenuButton,
	SidebarMenuItem,
} from '@/components/ui/sidebar';
import { useTranslation } from '@/i18n/useI18n';

export function AppSidebar() {
	const navigate = useNavigate();
	const location = useLocation();
	const { t } = useTranslation();

	const logout = () => {
		localStorage.removeItem(TOKEN_KEY);
		localStorage.removeItem(USER_KEY);
		// Leave the deep /chat route so a hard navigation cannot collide with
		// the backend /chat API prefix after the token is gone.
		window.location.replace('/');
	};

	return (
		<Sidebar
			collapsible="none"
			className="w-[calc(var(--sidebar-width-icon)+1px)]! bg-transparent"
		>
			<SidebarHeader>
				<div className="flex items-center justify-center size-8 mt-2 rounded-full bg-primary text-primary-foreground text-sm font-semibold">
					AI
				</div>
			</SidebarHeader>
			<SidebarContent>
				<SidebarGroup>
					<SidebarGroupContent>
						<SidebarMenu>
							<SidebarMenuItem>
								<SidebarMenuButton
									tooltip={{ children: t('nav.chat'), hidden: false }}
									isActive={location.pathname.startsWith('/chat')}
									onClick={() => navigate('/chat')}
									className="justify-center"
								>
									<BotMessageSquare />
								</SidebarMenuButton>
							</SidebarMenuItem>
							<SidebarMenuItem>
								<SidebarMenuButton
									tooltip={{ children: t('nav.spaces'), hidden: false }}
									isActive={location.pathname.startsWith('/spaces')}
									onClick={() => navigate('/spaces')}
									className="justify-center"
								>
									<Boxes />
								</SidebarMenuButton>
							</SidebarMenuItem>
						</SidebarMenu>
					</SidebarGroupContent>
				</SidebarGroup>
			</SidebarContent>
			<SidebarFooter>
				<SidebarMenu>
					<SidebarMenuItem>
						<SidebarMenuButton
							tooltip={{ children: t('nav.logout'), hidden: false }}
							onClick={logout}
							className="justify-center"
						>
							<LogOut />
						</SidebarMenuButton>
					</SidebarMenuItem>
				</SidebarMenu>
			</SidebarFooter>
		</Sidebar>
	);
}
```

- [ ] **Step 3: 补中文文案**

`zh.json` 顶层（`common` 同级）增加：

```json
"nav": {
	"chat": "聊天",
	"spaces": "空间",
	"logout": "退出登录"
},
```

`chat.space` 对象内增加：

```json
"selectSpace": "从左侧选择一个空间开始",
"back": "返回空间列表",
"sessionsLabel": "空间会话",
"noSessions": "该空间还没有会话",
"sessionsLoadFailed": "会话加载失败"
```

- [ ] **Step 4: 补英文文案**

`en.json` 顶层（`common` 同级）增加：

```json
"nav": {
	"chat": "Chat",
	"spaces": "Spaces",
	"logout": "Sign out"
},
```

`chat.space` 对象内增加：

```json
"selectSpace": "Select a space on the left to get started",
"back": "Back to spaces",
"sessionsLabel": "Space sessions",
"noSessions": "No sessions in this space yet",
"sessionsLoadFailed": "Failed to load sessions"
```

- [ ] **Step 5: 删除旧组件并确认无引用**

```bash
rm user-web/src/components/space/SpaceList.tsx
grep -rn "SpaceList" user-web/src || true
```

Expected: 无输出。

- [ ] **Step 6: 构建与 lint**

Run:
```bash
cd user-web && npm run build
cd user-web && npm run lint
```
Expected: build 通过；lint 0 error。

- [ ] **Step 7: 提交**

```bash
git add user-web/src/App.tsx user-web/src/components/layout/AppSidebar.tsx user-web/src/i18n/locales/zh.json user-web/src/i18n/locales/en.json user-web/src/components/space/SpaceList.tsx
git commit -m "feat(user-web): add spaces entry and remove mixed session list"
```

---

### Task 6: 最终验证

**Files:**
- 无新增改动；只验证。

- [ ] **Step 1: 全量构建与 lint**

```bash
cd user-web && npm run build
cd user-web && npm run lint
```

Expected: build 通过；lint 0 error（允许既有 warning）。

- [ ] **Step 2: 启动服务做手动验收（若环境可用）**

```bash
cd user-web && npm run dev
```

后端已在 `localhost:8000` 运行（Docker）。按以下清单验收：

1. 图标栏「聊天」：只显示临时会话与历史会话；新建会话后 URL 为 `/chat/:agentId/:sessionId`。
2. 图标栏「空间」：进入 `/spaces/:agentId`，显示空间列表；切换智能体后列表与 URL 同步。
3. 点空间 → 二级会话列表；有会话时自动打开最近一个（`updated_at` 最新）。
4. 空间内「新建会话」创建到当前空间；重命名、删除会话正常。
5. 新建空间 → 直接进入该空间；重命名、删除空间；删除当前空间后回到一级。
6. 浏览器前进/后退、刷新、直接粘贴 `/spaces/:agentId/:spaceId/:sessionId` 均落到正确位置。
7. 旧链接 `/chat/:agentId/:spaceSessionId` 自动跳到 `/spaces/:agentId/:spaceId/:sessionId`。
8. 移动端宽度：空间栏以抽屉打开，选中会话后抽屉关闭。
9. 空间列表/会话列表加载失败时显示 `Alert` + 重试（可临时断网或改错接口验证）。

- [ ] **Step 3: 记录结果**

在最终回复中逐项说明通过/未验证；若未启动服务，明确写「手动验收未执行」。

- [ ] **Step 4: 提交（如有验收中产生的小修复）**

```bash
git add -A user-web/src
git commit -m "fix(user-web): address spaces page verification findings"
```

若没有改动则跳过本步。

---

## Self-Review

- **Spec coverage**：图标栏入口（Task 5）、聊天页精简（Task 2）、两级空间栏（Task 3）、自动打开最近会话与重定向（Task 4）、共享分组/操作（Task 1）、错误态（Task 3）、文案（Task 5）、验收（Task 6）。
- **Placeholder scan**：无 TBD/TODO；所有代码步骤给出完整实现。
- **Type consistency**：`groupSessions`、`SessionGroup`、`useSessionActions`、`SpaceSidebar` 的 props 在 Task 1/3/4 间一致；`SpacesPage` 使用的 `SpacesPage` 名称与 Task 5 导入一致；`spaceSessions`、`activeSessionId`、`showSourceIcons` 命名一致。
- **已知取舍**：一级页空间菜单不提供「新建会话」（避免进入空间时自动打开最近会话与直接新建冲突）；新建会话只在二级页。
