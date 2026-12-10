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
