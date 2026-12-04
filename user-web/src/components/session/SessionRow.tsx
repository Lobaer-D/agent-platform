import {
	BotMessageSquare,
	Cable,
	CalendarClock,
	Ellipsis,
	Pencil,
	Trash2,
	Users,
	type LucideIcon,
} from 'lucide-react';

import type { SessionRecord, SessionSourceKind } from '@/api';
import {
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
	SidebarMenuAction,
	SidebarMenuBadge,
	SidebarMenuButton,
	SidebarMenuItem,
} from '@/components/ui/sidebar';
import { useTranslation } from '@/i18n/useI18n';

const SOURCE_ICON: Record<SessionSourceKind, LucideIcon> = {
	user: BotMessageSquare,
	schedule: CalendarClock,
	channel: Cable,
	team: Users,
};

interface Props {
	session: SessionRecord;
	active: boolean;
	showSourceIcon: boolean;
	badgeText: string;
	onOpen: () => void;
	onRename: () => void;
	onDelete: () => void;
}

export function SessionRow({
	session,
	active,
	showSourceIcon,
	badgeText,
	onOpen,
	onRename,
	onDelete,
}: Props) {
	const { t } = useTranslation();
	const SourceIcon = SOURCE_ICON[session.origin.type] ?? BotMessageSquare;

	return (
		<SidebarMenuItem>
			<SidebarMenuButton
				className="text-muted-foreground hover:text-foreground group-has-data-[sidebar=menu-action]/menu-item:pr-16"
				isActive={active}
				onClick={onOpen}
			>
				{showSourceIcon && <SourceIcon />}
				<span className="truncate">{session.config.name || session.id}</span>
			</SidebarMenuButton>
			<SidebarMenuBadge className="max-md:hidden group-hover/menu-item:hidden group-has-focus-visible/menu-item:hidden group-has-data-[state=open]/menu-item:hidden text-text-tertiary! font-mono">
				{badgeText}
			</SidebarMenuBadge>
			<DropdownMenu>
				<DropdownMenuTrigger asChild>
					<SidebarMenuAction className="md:opacity-0 group-hover/menu-item:opacity-100 group-has-focus-visible/menu-item:opacity-100 aria-expanded:opacity-100 peer-data-active/menu-button:text-sidebar-accent-foreground">
						<Ellipsis />
					</SidebarMenuAction>
				</DropdownMenuTrigger>
				<DropdownMenuContent className="w-auto" side="right" align="start">
					<DropdownMenuItem onClick={onRename}>
						<Pencil />
						{t('session-menu.rename')}
					</DropdownMenuItem>
					<DropdownMenuItem variant="destructive" onClick={onDelete}>
						<Trash2 />
						{t('session-menu.delete')}
					</DropdownMenuItem>
				</DropdownMenuContent>
			</DropdownMenu>
		</SidebarMenuItem>
	);
}
