import { getApiBaseUrl } from '../api/client';
import { AgentMessageData, AgentResult, AgentState } from './orderingAgent';
import {
  normalizeCart,
  normalizeConfirmation,
  normalizeMenu,
  normalizeOrder,
  normalizeOrderList,
  normalizeRestaurantList,
} from './normalize';
import { AgentProvider, AgentTurnContext, ScriptedAgentProvider } from './provider';

interface AgentToolCallRecord {
  name: string;
  arguments: Record<string, unknown>;
  ok: boolean;
  policy_denied: boolean;
  error: string | null;
  result: unknown;
}

interface AgentChatResponse {
  reply: string;
  provider: string;
  model: string | null;
  tool_calls: AgentToolCallRecord[];
  usage: Record<string, unknown> | null;
}

function artifactFromToolCalls(records: AgentToolCallRecord[]): AgentMessageData | undefined {
  for (const record of [...records].reverse()) {
    if (!record.ok || record.result === null || record.result === undefined) continue;
    const result = record.result;
    switch (record.name) {
      case 'search_restaurants': {
        const list = normalizeRestaurantList(result);
        if (list.items.length) return { type: 'restaurants', items: list.items };
        break;
      }
      case 'get_menu': {
        const menu = normalizeMenu(result);
        if (menu.restaurant?.id) return { type: 'menu', restaurant: menu.restaurant, items: menu.items };
        break;
      }
      case 'view_cart':
      case 'add_to_cart':
        return { type: 'cart', cart: normalizeCart(result) };
      case 'preview_order':
        return { type: 'confirmation', confirmation: normalizeConfirmation(result) };
      case 'place_order':
      case 'cancel_order':
        return { type: 'order', order: normalizeOrder(result) };
      case 'track_order': {
        if (record.arguments?.order_id) return { type: 'order', order: normalizeOrder(result) };
        const orders = normalizeOrderList(result);
        if (orders.items.length) return { type: 'orders', orders: orders.items };
        break;
      }
      default:
        break;
    }
  }
  return undefined;
}

function pendingConfirmationFromRecords(records: AgentToolCallRecord[]): AgentState['pendingConfirmation'] {
  for (const record of [...records].reverse()) {
    if (record.name !== 'preview_order' || !record.ok || !record.result) continue;
    try {
      return normalizeConfirmation(record.result);
    } catch {
      return null;
    }
  }
  return null;
}

export class OpenAiAgentProvider implements AgentProvider {
  readonly id = 'openai';
  private readonly scripted = new ScriptedAgentProvider();
  private warnedFallback = false;

  async handleTurn(ctx: AgentTurnContext): Promise<AgentResult> {
    if (!ctx.token) {
      return this.scripted.handleTurn(ctx);
    }
    const history = (ctx.history || [])
      .slice(-30)
      .map((item) => ({ role: item.role === 'agent' ? 'agent' : 'user', content: item.text }));
    const body: Record<string, unknown> = {
      messages: [...history, { role: 'user', content: ctx.input }],
      pending_confirmation: ctx.pendingConfirmation ?? null,
    };

    let response: Response;
    try {
      response = await fetch(`${getApiBaseUrl()}/api/agent/chat`, {
        method: 'POST',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
          Authorization: `Bearer ${ctx.token}`,
        },
        body: JSON.stringify(body),
      });
    } catch {
      this.warnFallback('network');
      return this.scripted.handleTurn(ctx);
    }

    const payload = (await response.json().catch(() => null)) as
      | (AgentChatResponse & { error?: { code?: string; message?: string } })
      | null;

    if (!response.ok) {
      const code = payload?.error?.code;
      if (response.status === 503 && code === 'AGENT_UNAVAILABLE') {
        this.warnFallback('unavailable');
        return this.scripted.handleTurn(ctx);
      }
      const message = payload?.error?.message || `Agent request failed with status ${response.status}.`;
      return {
        state: { ...ctx.state, awaiting: null },
        message: {
          id: `${Date.now()}-agent-error`,
          role: 'agent',
          text: `The OpenAI assistant could not complete that request: ${message}`,
          createdAt: Date.now(),
        },
      };
    }

    if (!payload) {
      return {
        state: { ...ctx.state, awaiting: null },
        message: {
          id: `${Date.now()}-agent-error`,
          role: 'agent',
          text: 'The OpenAI assistant returned an unreadable response.',
          createdAt: Date.now(),
        },
      };
    }

    const records = payload.tool_calls || [];
    const data = artifactFromToolCalls(records);
    const pendingConfirmation = pendingConfirmationFromRecords(records);
    const state: AgentState = {
      ...ctx.state,
      awaiting: null,
      pendingConfirmation: pendingConfirmation ?? ctx.state.pendingConfirmation,
      cart: data?.type === 'cart' ? data.cart : ctx.state.cart,
    };

    const denied = records.filter((record) => record.policy_denied);
    const reply = payload.reply || 'Done.';
    const suffix = denied.length
      ? `\n\n(Note: I held back ${denied.length} action${denied.length === 1 ? '' : 's'} pending your explicit confirmation.)`
      : '';

    return {
      state,
      message: {
        id: `${Date.now()}-openai`,
        role: 'agent',
        text: `${reply}${suffix}`,
        data,
        createdAt: Date.now(),
      },
    };
  }

  private warnFallback(reason: string): void {
    if (this.warnedFallback) return;
    this.warnedFallback = true;
    console.warn(`[agent] OpenAI provider unavailable (${reason}); using scripted fallback for this session.`);
  }
}

export function createAgentProvider(): AgentProvider {
  const id = String(import.meta.env.VITE_AGENT_PROVIDER || 'scripted').toLowerCase();
  if (id === 'openai') return new OpenAiAgentProvider();
  if (id === 'scripted' || id === 'deterministic') return new ScriptedAgentProvider();
  throw new Error(`Unknown VITE_AGENT_PROVIDER "${id}". Use "scripted" or "openai".`);
}
