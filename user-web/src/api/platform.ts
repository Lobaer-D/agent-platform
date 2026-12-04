import { client } from './client';
import type { ChatModelConfig } from './types';

export interface MyAgent {
	owner_id: string;
	agent_id: string;
	name: string;
	system_prompt: string;
	default_chat_model_config: ChatModelConfig | null;
}

let cache: { at: number; map: Map<string, MyAgent> } | null = null;

export async function loadMyAgentMap(force = false): Promise<Map<string, MyAgent>> {
	if (!force && cache && Date.now() - cache.at < 30_000) return cache.map;
	const response = await client.get<{ items: MyAgent[]; total: number }>('/api/agents');
	const map = new Map(response.items.map((agent) => [agent.agent_id, agent]));
	cache = { at: Date.now(), map };
	return map;
}

export async function getAgentModelConfig(
	agentId: string,
): Promise<ChatModelConfig | null> {
	const map = await loadMyAgentMap();
	return map.get(agentId)?.default_chat_model_config ?? null;
}

export interface Space {
	id: string;
	name: string;
	auto_created: boolean;
	session_count: number;
	last_active_at: string;
}

export async function listSpaces(agentId: string): Promise<Space[]> {
	const response = await client.get<{ items: Space[] }>(
		`/api/agents/${encodeURIComponent(agentId)}/spaces`,
	);
	return response.items;
}

export async function createSpace(agentId: string, name?: string): Promise<Space> {
	return client.post(`/api/agents/${encodeURIComponent(agentId)}/spaces`, name ? { name } : {});
}

export async function renameSpace(
	agentId: string,
	spaceId: string,
	name: string,
): Promise<Space> {
	return client.patch(
		`/api/agents/${encodeURIComponent(agentId)}/spaces/${spaceId}`,
		{ name },
	);
}

export async function deleteSpace(agentId: string, spaceId: string): Promise<void> {
	await client.delete(`/api/agents/${encodeURIComponent(agentId)}/spaces/${spaceId}`);
}

/**
 * Create a session pre-configured by the admin preset. When `spaceId` is
 * omitted the backend creates a temporary space for this session.
 */
export async function createPlatformSession(
	agentId: string,
	spaceId?: string,
): Promise<{ session_id: string; space_id: string; warnings: string[] }> {
	return client.post(
		`/api/agents/${encodeURIComponent(agentId)}/sessions`,
		spaceId ? { space_id: spaceId } : {},
	);
}
