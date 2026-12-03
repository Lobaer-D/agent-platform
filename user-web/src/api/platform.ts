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

/**
 * Create a session pre-configured by the admin preset. Users never pick
 * the model, tools, skills or knowledge bases themselves.
 */
export async function createPlatformSession(
	agentId: string,
): Promise<{ session_id: string; warnings: string[] }> {
	return client.post(`/api/agents/${encodeURIComponent(agentId)}/sessions`);
}
