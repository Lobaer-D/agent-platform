import { useState } from 'react';
import type { FormEvent } from 'react';

import { TOKEN_KEY, USER_KEY } from '@/api/client';

export function LoginPage() {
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
					typeof data.detail === 'string' ? data.detail : '登录失败',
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
		<div className="min-h-dvh flex items-center justify-center bg-background px-4">
			<form
				onSubmit={submit}
				className="w-[360px] rounded-xl border p-8 shadow-sm space-y-4"
			>
				<h1 className="text-xl font-semibold">登录智能体平台</h1>
				<div className="space-y-1">
					<label htmlFor="login-username" className="text-sm font-medium">
						用户名
					</label>
					<input
						id="login-username"
						className="w-full rounded-md border px-3 py-2"
						placeholder="用户名"
						value={username}
						onChange={(event) => setUsername(event.target.value)}
						autoComplete="username"
						required
					/>
				</div>
				<div className="space-y-1">
					<label htmlFor="login-password" className="text-sm font-medium">
						密码
					</label>
					<input
						id="login-password"
						className="w-full rounded-md border px-3 py-2"
						placeholder="密码"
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
					className="w-full rounded-md bg-primary px-3 py-2 text-primary-foreground disabled:opacity-50"
					type="submit"
					disabled={loading || !username || !password}
				>
					{loading ? '登录中…' : '登录'}
				</button>
			</form>
		</div>
	);
}
