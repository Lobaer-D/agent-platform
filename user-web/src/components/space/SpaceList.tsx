import { ChevronRight, Ellipsis, Pencil, Plus, Trash2 } from 'lucide-react';
import { useState } from 'react';

import type { SessionRecord, SessionView } from '@/api';
import { isTemporaryWorkspaceId, type Space } from '@/api/platform';
import { SessionRow } from '@/components/session/SessionRow';
import {
	Collapsible,
	CollapsibleContent,
	CollapsibleTrigger,
} from '@/components/ui/collapsible';
import {
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
	SidebarMenu,
	SidebarMenuAction,
	SidebarMenuBadge,
	SidebarMenuButton,
	SidebarMenuItem,
} from '@/components/ui/sidebar';
import { useTranslation } from '@/i18n/useI18n';
import { formatBeijing } from '@/lib/time';

interface Props {
	spaces: Space[];
	sessions: SessionView[];
	activeSessionId: string | null;
	selectedSpaceId: string | null;
	showSourceIcons: boolean;
	onSelectSpace: (spaceId: string) => void;
	onOpenSession: (session: SessionRecord) => void;
	onNewSession: (spaceId: string) => void;
	onRenameSpace: (space: Space) => void;
	onDeleteSpace: (space: Space) => void;
	onRenameSession: (session: SessionRecord) => void;
	onDeleteSession: (session: SessionRecord) => void;
}

function groupSessions(spaces: Space[], sessions: SessionView[]) {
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

interface SessionGroupProps {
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
function SessionGroup({
	label,
	views,
	activeSessionId,
	showSourceIcons,
	badgePattern,
	onOpenSession,
	onRenameSession,
	onDeleteSession,
}: SessionGroupProps) {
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
								badgeText={formatBeijing(
									view.session.created_at,
									badgePattern,
								)}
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

export function SpaceList({
	spaces,
	sessions,
	activeSessionId,
	selectedSpaceId,
	showSourceIcons,
	onSelectSpace,
	onOpenSession,
	onNewSession,
	onRenameSpace,
	onDeleteSpace,
	onRenameSession,
	onDeleteSession,
}: Props) {
	const { t } = useTranslation();
	const [openIds, setOpenIds] = useState<Record<string, boolean>>({});
	const { bySpace, temporary, legacy } = groupSessions(spaces, sessions);

	return (
		<>
			{spaces.map((space) => {
				const open = openIds[space.id] ?? true;
				const spaceSessions = bySpace.get(space.id) ?? [];
				return (
					<Collapsible
						key={space.id}
						asChild
						open={open}
						onOpenChange={(value) =>
							setOpenIds((current) => ({ ...current, [space.id]: value }))
						}
					>
						<SidebarMenuItem>
							<CollapsibleTrigger asChild>
								<SidebarMenuButton
									isActive={selectedSpaceId === space.id}
									onClick={() => onSelectSpace(space.id)}
								>
									<ChevronRight
										className={
											open
												? 'rotate-90 transition-transform'
												: 'transition-transform'
										}
									/>
									<span className="truncate">{space.name}</span>
								</SidebarMenuButton>
							</CollapsibleTrigger>
							<SidebarMenuBadge className="max-md:hidden group-hover/menu-item:hidden group-has-focus-visible/menu-item:hidden text-text-tertiary! font-mono">
								{space.session_count}
							</SidebarMenuBadge>
							<DropdownMenu>
								<DropdownMenuTrigger asChild>
									<SidebarMenuAction className="md:opacity-0 group-hover/menu-item:opacity-100 group-has-focus-visible/menu-item:opacity-100 aria-expanded:opacity-100 peer-data-active/menu-button:text-sidebar-accent-foreground">
										<Ellipsis />
									</SidebarMenuAction>
								</DropdownMenuTrigger>
								<DropdownMenuContent className="w-auto" side="right" align="start">
									<DropdownMenuItem onClick={() => onNewSession(space.id)}>
										<Plus />
										{t('chat.space.newSession')}
									</DropdownMenuItem>
									<DropdownMenuItem onClick={() => onRenameSpace(space)}>
										<Pencil />
										{t('session-menu.rename')}
									</DropdownMenuItem>
									<DropdownMenuItem
										variant="destructive"
										onClick={() => onDeleteSpace(space)}
									>
										<Trash2 />
										{t('session-menu.delete')}
									</DropdownMenuItem>
								</DropdownMenuContent>
							</DropdownMenu>
							<CollapsibleContent>
								<SidebarMenu className="pl-4">
									{spaceSessions.map((view) => (
										<SessionRow
											key={view.session.id}
											session={view.session}
											active={activeSessionId === view.session.id}
											showSourceIcon={showSourceIcons}
											badgeText={formatBeijing(view.session.created_at, 'HH:mm')}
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
			})}

			{temporary.length > 0 && (
				<SessionGroup
					label={t('chat.space.temporary')}
					views={temporary}
					activeSessionId={activeSessionId}
					showSourceIcons={showSourceIcons}
					badgePattern="HH:mm"
					onOpenSession={onOpenSession}
					onRenameSession={onRenameSession}
					onDeleteSession={onDeleteSession}
				/>
			)}

			{legacy.length > 0 && (
				<SessionGroup
					label={t('chat.space.legacy')}
					views={legacy}
					activeSessionId={activeSessionId}
					showSourceIcons={showSourceIcons}
					badgePattern="MMM dd"
					onOpenSession={onOpenSession}
					onRenameSession={onRenameSession}
					onDeleteSession={onDeleteSession}
				/>
			)}
		</>
	);
}
