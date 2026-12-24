import { McpClient } from '../api/mcpClient';
import { UserMe } from '../types';
import { AgentResult, AgentState, processAgentInput } from './orderingAgent';

export interface AgentTurnContext {
  state: AgentState;
  input: string;
  mcp: McpClient;
  profile: UserMe;
  token?: string;
  history?: Array<{ role: 'user' | 'agent'; text: string }>;
  pendingConfirmation?: {
    confirmation_id: string;
    total_inr: string;
    requires_high_value_confirm: boolean;
  } | null;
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
