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
								badgeText={formatBeijing(view.session.updated_at, badgePattern)}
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
