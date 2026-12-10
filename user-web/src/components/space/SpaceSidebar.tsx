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
