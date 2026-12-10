import { useState } from 'react';
import type { FormEvent } from 'react';
import { Link, Navigate } from 'react-router-dom';

import { getToken, TOKEN_KEY, USER_KEY } from '@/api/client';
import { RoboWordmark } from '@/components/brand/RoboLogo';
import { useTranslation } from '@/i18n/useI18n';

export function LoginPage() {
	const { t } = useTranslation();

	// Already signed in (e.g. a stale /login bookmark): go straight to
	// the app instead of showing a form that cannot improve anything.
	if (getToken()) return <Navigate to="/chat" replace />;
	const [username, setUsername] = useState('');
	const [password, setPassword] = useState('');
	const [loading, setLoading] = useState(false);
	const [error, setError] = useState('');

	const submit = async (event: FormEvent) => {
		event.preventDefault();
		setLoading(true);
		setError('');
		try {
			const response = await fetch('/api/auth/login', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ username, password }),
			});
			const data = await response.json();
			if (!response.ok) {
				throw new Error(
					typeof data.detail === 'string' ? data.detail : t('login.failed'),
				);
			}
			localStorage.setItem(TOKEN_KEY, data.access_token);
			localStorage.setItem(USER_KEY, JSON.stringify(data.user));
			// Reload from the root: the current URL may be a /chat deep link
			// that collides with the backend's /chat API prefix.
			window.location.replace('/');
		} catch (err) {
			setError((err as Error).message);
		} finally {
			setLoading(false);
		}
	};

	return (
		<div className="min-h-dvh flex flex-col items-center justify-center bg-background px-4">
			<Link to="/welcome" className="mb-8" aria-label={t('login.backHome')}>
				<RoboWordmark size={44} />
			</Link>
			<form
				onSubmit={submit}
				className="w-[360px] rounded-xl border bg-card p-8 shadow-sm space-y-4"
			>
				<div className="space-y-1">
					<h1 className="text-xl font-semibold">{t('login.title')}</h1>
					<p className="text-muted-foreground text-sm">{t('login.subtitle')}</p>
				</div>
				<div className="space-y-1">
					<label htmlFor="login-username" className="text-sm font-medium">
						{t('login.username')}
					</label>
					<input
						id="login-username"
						className="w-full rounded-md border px-3 py-2"
						placeholder={t('login.usernamePlaceholder')}
						value={username}
						onChange={(event) => setUsername(event.target.value)}
						autoComplete="username"
						required
					/>
				</div>
				<div className="space-y-1">
					<label htmlFor="login-password" className="text-sm font-medium">
						{t('login.password')}
					</label>
					<input
						id="login-password"
						className="w-full rounded-md border px-3 py-2"
						placeholder={t('login.password')}
						type="password"
						value={password}
						onChange={(event) => setPassword(event.target.value)}
						autoComplete="current-password"
						required
					/>
				</div>
				{error ? (
					<p role="alert" className="text-sm text-destructive">
						{error}
					</p>
				) : null}
				<button
					className="w-full rounded-md bg-brand px-3 py-2 font-medium text-brand-foreground transition-opacity hover:opacity-90 disabled:opacity-50"
					type="submit"
					disabled={loading || !username || !password}
				>
					{loading ? t('login.submitting') : t('login.submit')}
				</button>
			</form>
			<Link
				to="/welcome"
				className="mt-6 text-sm text-muted-foreground hover:text-foreground"
			>
				{t('login.backHome')}
			</Link>
		</div>
	);
}
