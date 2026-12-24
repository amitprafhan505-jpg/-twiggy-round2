import { McpClient } from '../api/mcpClient';
import { UserMe } from '../types';
import { AgentResult, AgentState, processAgentInput } from './orderingAgent';

export interface AgentTurnContext {
  state: AgentState;
  input: string;
  mcp: McpClient;
  profile: UserMe;
}

export interface AgentProvider {
  readonly id: string;
  handleTurn(ctx: AgentTurnContext): Promise<AgentResult>;
}

export class ScriptedAgentProvider implements AgentProvider {
  readonly id = 'scripted';

  async handleTurn(ctx: AgentTurnContext): Promise<AgentResult> {
    return processAgentInput(ctx.state, ctx.input, ctx.mcp, ctx.profile);
  }
}

export function createAgentProvider(): AgentProvider {
  const id = String(import.meta.env.VITE_AGENT_PROVIDER || 'scripted').toLowerCase();
  if (id === 'scripted' || id === 'deterministic') {
    return new ScriptedAgentProvider();
  }
  throw new Error(
    `Agent provider "${id}" is not implemented. Only the scripted provider ships in Phase 6; ` +
      'register a new AgentProvider implementation (e.g. an OpenAI-backed one calling through a backend proxy) to enable it.',
  );
}
