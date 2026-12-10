import { ArrowRight, Boxes, Sparkles, Wand2 } from 'lucide-react';
import { useNavigate } from 'react-router-dom';

import { RoboWordmark } from '@/components/brand/RoboLogo';
import { useTranslation } from '@/i18n/useI18n';

/**
 * Public landing page shown before sign-in.
 *
 * Ported from the RoBo brand hero: a dark, quiet canvas with a single
 * coral accent, the wordmark, the slogan and one primary action. The
 * feature row exists so the secondary "看看怎么用" action has somewhere
 * to scroll to on a real page (the original mock was a fixed viewport).
 */
export function WelcomePage() {
	const navigate = useNavigate();
	const { t } = useTranslation();

	const features = [
		{
			icon: Sparkles,
			title: t('welcome.feature1.title'),
			body: t('welcome.feature1.body'),
		},
		{
			icon: Wand2,
			title: t('welcome.feature2.title'),
			body: t('welcome.feature2.body'),
		},
		{
			icon: Boxes,
			title: t('welcome.feature3.title'),
			body: t('welcome.feature3.body'),
		},
	];

	return (
		<div className="relative min-h-dvh overflow-x-hidden bg-[#0A0A0B] text-[#F2EFEB]">
			{/* Coral glow behind the hero. */}
			<div
				aria-hidden="true"
				className="pointer-events-none absolute left-1/2 top-[34%] h-[720px] w-[1300px] max-w-none -translate-x-1/2 -translate-y-1/2 rounded-full blur-[56px]"
				style={{
					background:
						'radial-gradient(circle, rgba(255,92,70,.20) 0%, rgba(255,92,70,.045) 48%, transparent 70%)',
				}}
			/>
			{/* Fine grain, keeps the large dark field from banding. */}
			<div
				aria-hidden="true"
				className="pointer-events-none absolute inset-0 opacity-[0.045] mix-blend-overlay"
				style={{
					backgroundImage:
						"url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='300' height='300'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='4'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E\")",
				}}
			/>

			<header className="relative z-10 mx-auto flex h-[84px] max-w-[1600px] items-center justify-between px-6 sm:px-12 lg:px-[72px]">
				<button
					type="button"
					onClick={() => navigate('/welcome')}
					aria-label={t('brand.name')}
					className="flex items-center"
				>
					<RoboWordmark size={30} />
				</button>
				<nav className="flex items-center gap-6 sm:gap-9">
					<a
						href="#features"
						className="hidden text-sm tracking-[0.04em] text-[#8C8985] transition-colors hover:text-[#E4E1DD] sm:inline"
					>
						{t('welcome.nav.features')}
					</a>
					<button
						type="button"
						onClick={() => navigate('/login')}
						className="rounded-full border border-white/15 px-5 py-2 text-sm tracking-[0.06em] text-[#E4E1DD] transition-colors hover:border-white/30 hover:bg-white/5"
					>
						{t('welcome.nav.login')}
					</button>
				</nav>
			</header>

			<main className="relative z-10 mx-auto flex min-h-[calc(100dvh-84px)] max-w-[1100px] flex-col items-center justify-center px-6 pb-24 text-center">
				<div className="mb-10 inline-flex items-center gap-2 rounded-full border border-[#FF5C46]/30 bg-[#FF5C46]/[0.07] px-4 py-1.5 text-[13px] tracking-[0.04em] text-[#E8A79C]">
					<span className="size-1.5 rounded-full bg-[#FF5C46] shadow-[0_0_10px_rgba(255,92,70,.9)]" />
					{t('welcome.badge')}
				</div>

				<h1 className="text-[44px] font-semibold leading-[1.18] tracking-[0.02em] sm:text-[64px] lg:text-[76px]">
					{t('welcome.titleLead')}
					<em className="not-italic text-[#FF5C46]">{t('welcome.titleAccent')}</em>
				</h1>

				<p className="mt-7 max-w-xl text-base leading-relaxed tracking-[0.05em] text-[#8A8783] sm:text-[19px]">
					{t('welcome.subtitle')}
				</p>

				<div className="mt-12 flex flex-col items-center gap-4 sm:flex-row">
					<button
						type="button"
						onClick={() => navigate('/login')}
						className="inline-flex items-center gap-2 rounded-full bg-[#FF5C46] px-9 py-4 font-medium text-[#1A0C09] shadow-[0_14px_34px_rgba(255,92,70,.26)] transition-transform hover:-translate-y-0.5"
					>
						{t('welcome.ctaPrimary')}
						<ArrowRight className="size-4" aria-hidden="true" />
					</button>
					<a
						href="#features"
						className="inline-flex items-center rounded-full border border-white/15 px-9 py-4 font-medium text-[#D9D6D2] transition-colors hover:border-white/30 hover:bg-white/5"
					>
						{t('welcome.ctaSecondary')}
					</a>
				</div>
			</main>

			<section
				id="features"
				className="relative z-10 mx-auto grid max-w-[1100px] gap-4 px-6 pb-28 sm:grid-cols-3"
			>
				{features.map(({ icon: Icon, title, body }) => (
					<div
						key={title}
						className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-7 text-left"
					>
						<div className="mb-5 inline-flex size-10 items-center justify-center rounded-xl bg-[#FF5C46]/10 text-[#FF5C46]">
							<Icon className="size-5" aria-hidden="true" />
						</div>
						<h2 className="text-lg font-medium tracking-wide">{title}</h2>
						<p className="mt-2 text-sm leading-relaxed text-[#8A8783]">{body}</p>
					</div>
				))}
			</section>

			<footer className="relative z-10 border-t border-white/[0.06] py-8 text-center text-xs tracking-[0.22em] text-[#4E4C49]">
				ROBO · AI AGENT PLATFORM
			</footer>
		</div>
	);
}
