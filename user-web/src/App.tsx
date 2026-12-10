import { QueryClientProvider } from '@tanstack/react-query';
import { Onborda, OnbordaProvider } from 'onborda';
import { useEffect, useMemo } from 'react';
import {
	createBrowserRouter,
	Navigate,
	RouterProvider,
} from 'react-router-dom';
import { Toaster } from 'sonner';

import { getToken } from '@/api/client';
import { RouteError } from '@/components/error/RouteError';
import { AppLayout } from '@/components/layout/AppLayout';
import { buildChatTour } from '@/components/tour/chatTourSteps';
import { TourCard } from '@/components/tour/TourCard';
import { UploadProvider } from '@/context/UploadContext';
import { subscribeToVoiceProfileChanges } from '@/hooks/useVoiceProfiles';
import { useTranslation } from '@/i18n/useI18n';
import { queryClient } from '@/lib/query-client';
import { ChatPage } from '@/pages/chat';
import { LoginPage } from '@/pages/login';
import { SpacesPage } from '@/pages/spaces';
import { WelcomePage } from '@/pages/welcome';

/**
 * Gate for the signed-in app. Unauthenticated visitors are sent to the
 * public landing page; the app chrome only mounts once a token exists.
 */
function RequireAuth() {
	if (!getToken()) return <Navigate to="/welcome" replace />;
	return <AppLayout />;
}

const router = createBrowserRouter([
	{ path: '/welcome', element: <WelcomePage />, errorElement: <RouteError /> },
	{ path: '/login', element: <LoginPage />, errorElement: <RouteError /> },
	{
		element: <RequireAuth />,
		errorElement: <RouteError />,
		children: [
			{
				// Content-level boundary: a crash in a page replaces only
				// the Outlet area, so AppLayout (the icon rail / nav) stays
				// usable. The parent route keeps its own errorElement as a
				// last-resort catch-all for AppLayout/AppSidebar crashes.
				errorElement: <RouteError />,
				children: [
					{ path: '/', element: <Navigate to="/chat" replace /> },
					{
						path: '/chat/:agentId?/:sessionId?/:memberId?',
						element: <ChatPage />,
					},
					{
						path: '/spaces/:agentId?/:spaceId?/:sessionId?',
						element: <SpacesPage />,
					},
				],
			},
		],
	},
]);

function App() {
	const { t } = useTranslation();
	const tours = useMemo(() => [buildChatTour(t)], [t]);
	useEffect(subscribeToVoiceProfileChanges, []);

	return (
		<QueryClientProvider client={queryClient}>
			<OnbordaProvider>
				<Onborda
					steps={tours}
					cardComponent={TourCard}
					shadowOpacity="0.6"
					cardTransition={{ type: 'spring', duration: 0.4 }}
				>
					<UploadProvider>
						<RouterProvider router={router} />
					</UploadProvider>
					<Toaster richColors position="top-right" />
				</Onborda>
			</OnbordaProvider>
		</QueryClientProvider>
	);
}

export default App;
