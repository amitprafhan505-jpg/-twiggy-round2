import { ApiError } from '../types';

const MCP_BASE_URL = (import.meta.env.VITE_MCP_BASE_URL || 'http://localhost:8001/mcp').replace(/\/$/, '');
const PROTOCOL_VERSION = '2025-11-25';

export const MCP_TOOL_NAMES = [
  'search_restaurants',
  'get_menu',
  'add_to_cart',
  'view_cart',
  'preview_order',
  'place_order',
  'track_order',
  'cancel_order',
] as const;

export type McpToolName = (typeof MCP_TOOL_NAMES)[number];

interface JsonRpcResponse {
  jsonrpc?: string;
  id?: string | number | null;
  result?: unknown;
  error?: { code?: number; message?: string; data?: unknown };
}

function parseSseJson(text: string): unknown {
  const dataLines = text
    .split(/\r?\n/)
    .filter((line) => line.startsWith('data:'))
    .map((line) => line.slice(5).trim())
    .filter(Boolean);
  for (const line of dataLines.reverse()) {
    try {
      return JSON.parse(line) as unknown;
    } catch {
      // Try older SSE payloads before giving up.
    }
  }
  return null;
}

async function readJsonRpcResponse(response: Response): Promise<JsonRpcResponse> {
  const contentType = response.headers.get('content-type') || '';
  const text = await response.text();
  let payload: unknown = null;
  if (contentType.includes('text/event-stream')) {
    payload = parseSseJson(text);
  } else if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }

  if (payload && typeof payload === 'object' && 'jsonrpc' in payload) {
    return payload as JsonRpcResponse;
  }

  throw new ApiError(502, 'MCP_BAD_RESPONSE', 'The MCP server returned an unreadable response.');
}

export class McpClient {
  private initialized = false;
  private initPromise: Promise<void> | null = null;
  private sessionId: string | null = null;
  private requestId = 0;

  constructor(
    private readonly token: string,
    private readonly endpoint: string = MCP_BASE_URL,
  ) {}

  private headers(): Record<string, string> {
    const headers: Record<string, string> = {
      Accept: 'application/json, text/event-stream',
      Authorization: `Bearer ${this.token}`,
      'Content-Type': 'application/json',
      'MCP-Protocol-Version': PROTOCOL_VERSION,
    };
    if (this.sessionId) headers['Mcp-Session-Id'] = this.sessionId;
    return headers;
  }

  private async post(body: unknown, expectResponse = true): Promise<JsonRpcResponse | null> {
    let response: Response;
    try {
      response = await fetch(this.endpoint, {
        method: 'POST',
        headers: this.headers(),
        body: JSON.stringify(body),
      });
    } catch {
      throw new ApiError(0, 'MCP_NETWORK_ERROR', 'Unable to reach the Twiggy MCP server. Check that it is running on port 8001.');
    }

    const sessionHeader = response.headers.get('mcp-session-id');
    if (sessionHeader) this.sessionId = sessionHeader;

    if (!response.ok) {
      let message = `MCP request failed with status ${response.status}.`;
      let code = response.status === 401 ? 'AUTH_REQUIRED' : 'MCP_HTTP_ERROR';
      try {
        const text = await response.text();
        const parsed = JSON.parse(text) as { error?: { code?: string; message?: string } };
        if (parsed.error?.message) message = parsed.error.message;
        if (parsed.error?.code) code = parsed.error.code;
      } catch {
        // Keep the generic message.
      }
      throw new ApiError(response.status, code, message);
    }

    if (!expectResponse) return null;
    return readJsonRpcResponse(response);
  }

  private async initialize(): Promise<void> {
    if (this.initialized) return;
    if (!this.initPromise) {
      this.initPromise = (async () => {
        const response = await this.post({
          jsonrpc: '2.0',
          id: ++this.requestId,
          method: 'initialize',
          params: {
            protocolVersion: PROTOCOL_VERSION,
            capabilities: {},
            clientInfo: { name: 'twiggy-web', version: '0.1.0' },
          },
        });
        if (!response || response.error) {
          throw new ApiError(502, 'MCP_INITIALIZE_FAILED', response?.error?.message || 'MCP initialization failed.');
        }
        await this.post({ jsonrpc: '2.0', method: 'notifications/initialized' }, false);
        this.initialized = true;
      })().finally(() => {
        this.initPromise = null;
      });
    }
    await this.initPromise;
  }

  async callTool<T = unknown>(name: McpToolName, args: Record<string, unknown> = {}): Promise<T> {
    await this.initialize();
    const response = await this.post({
      jsonrpc: '2.0',
      id: ++this.requestId,
      method: 'tools/call',
      params: { name, arguments: args },
    });

    if (!response) throw new ApiError(502, 'MCP_EMPTY_RESPONSE', 'The MCP server returned no response.');
    if (response.error) {
      throw new ApiError(502, 'MCP_TOOL_ERROR', response.error.message || 'MCP tool call failed.');
    }

    const result = response.result as {
      isError?: boolean;
      content?: Array<{ type?: string; text?: string }>;
      structuredContent?: unknown;
    } | undefined;

    if (result?.isError) {
      const text = result.content?.find((item) => item.type === 'text')?.text || 'MCP tool call failed.';
      throw new ApiError(502, 'MCP_TOOL_ERROR', text);
    }

    const structured = result?.structuredContent;
    if (structured && typeof structured === 'object' && 'result' in structured) {
      return (structured as { result: T }).result;
    }
    if (structured !== undefined) return structured as T;

    const text = result?.content?.find((item) => item.type === 'text')?.text;
    if (text) {
      try {
        return JSON.parse(text) as T;
      } catch {
        return text as T;
      }
    }

    throw new ApiError(502, 'MCP_EMPTY_RESULT', 'The MCP tool returned no structured result.');
  }
}

export function unwrapVendorText(value: unknown): string {
  if (typeof value === 'string') return value;
  if (value && typeof value === 'object' && 'text' in value) {
    const text = (value as { text?: unknown }).text;
    return typeof text === 'string' ? text : '';
  }
  return '';
}
