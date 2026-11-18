import { ConfigurationError, requestHeaders } from './headers.js';
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';

export const VERSION = '0.1.6';

export function configuration(env = process.env, options = {}) {
  let url;
  const endpoint = options.url ?? env.CHANS_MCP_URL ?? 'https://api.chans.ai/mcp/';
  try {
    if (/\s/.test(endpoint)) throw new Error();
    url = new URL(endpoint);
  }
  catch { throw new ConfigurationError('CHANS_MCP_URL must be a valid endpoint URL.'); }
  const loopback = ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname);
  if ((url.protocol !== 'https:' && !(url.protocol === 'http:' && loopback)) ||
      url.username || url.password || url.search || url.hash) {
    throw new ConfigurationError('CHANS_MCP_URL requires HTTPS (HTTP is allowed on loopback), without credentials, query or fragment.');
  }
  const headers = requestHeaders(env, options.header);
  return { url, headers };
}

export class ConnectionError extends Error {}
const interrupted = ' Check operation status before retrying an interrupted tool call.';

function responseFailure(response, init) {
  if (init?.method !== 'POST') return;
  const status = response.status;
  const type = response.headers.get('content-type')?.toLowerCase() ?? '';
  let accessLogin = false;
  try {
    const target = new URL(response.headers.get('location'), response.url);
    accessLogin = target.hostname.endsWith('.cloudflareaccess.com') || target.pathname.startsWith('/cdn-cgi/access/');
  } catch { /* No usable redirect location. */ }
  if ((status >= 300 && status < 400 && accessLogin) ||
      response.headers.get('cf-mitigated') === 'challenge' ||
      (status === 403 && type.startsWith('text/html') && response.headers.get('server')?.toLowerCase().split(',').some(value => value.trim() === 'cloudflare'))) {
    return 'Cloudflare blocked MCP access. Check the service-token ID, secret and Access policy.';
  }
  if (status === 401) return 'MCP authentication failed (HTTP 401). Check the Chans API key; it may be invalid or revoked.';
  if (status === 403) return 'MCP access denied (HTTP 403). Check key permissions and any Cloudflare Access policy.';
  if (status >= 300 && status < 400) return 'MCP endpoint redirected. Use the final MCP URL and check gateway access; redirects are not followed.';
  if (status === 404 && new Headers(init.headers).has('mcp-session-id')) return 'MCP session is no longer available (HTTP 404). Reconnect the client.';
  if ([404, 405, 406, 415].includes(status)) return `Wrong MCP endpoint or transport (HTTP ${status}). Use the exact /mcp/ URL with Streamable HTTP.`;
  if (status === 400) return 'MCP request rejected (HTTP 400). Check client/server protocol compatibility.';
  if (status === 429) return 'MCP rate limit reached (HTTP 429). Wait before reconnecting.';
  if (status >= 500) return `MCP server or gateway failed (HTTP ${status}). Check service availability.`;
  if (status === 200 && type.startsWith('text/html')) return 'MCP endpoint returned a web page instead of protocol data. Check the endpoint and gateway access.';
}

function transport({ url, headers }) {
  let diagnostic;
  const remote = new StreamableHTTPClientTransport(url, {
    requestInit: { headers, redirect: 'manual' },
    // Observe status/headers only. SDK transports still own the response and protocol.
    fetch: async (input, init) => {
      try {
        const response = await fetch(input, { ...init, redirect: 'manual' });
        diagnostic = responseFailure(response, init) ?? diagnostic;
        return response;
      } catch (error) {
        diagnostic ??= 'Could not reach MCP. Check DNS, TLS, endpoint and network connectivity.';
        throw error;
      }
    },
    // SSE reconnection can resume streams; never replay a failed tool POST.
    reconnectionOptions: { maxRetries: 0, initialReconnectionDelay: 1000,
      maxReconnectionDelay: 1000, reconnectionDelayGrowFactor: 1 },
  });
  remote.connectionError = () => new ConnectionError(
    (diagnostic ?? 'MCP connection closed or protocol exchange failed. Reconnect and check endpoint compatibility.') + interrupted);
  return remote;
}

export async function doctor(config) {
  const client = new Client({ name: 'chans-mcp-doctor', version: VERSION });
  const remote = transport(config);
  try {
    await client.connect(remote);
    let cursor;
    let count = 0;
    do {
      const page = await client.listTools(cursor ? { cursor } : undefined);
      count += page.tools.length;
      cursor = page.nextCursor;
    } while (cursor);
    console.error(`Chans MCP connected; ${count} authorized tools available. No tools executed.`);
  } catch { throw remote.connectionError(); }
  finally { await client.close(); }
}

export async function bridge(config) {
  const local = new StdioServerTransport();
  const remote = transport(config);
  let initializeId;
  let closing = false;
  let rejectFailure;
  const failure = new Promise((_, reject) => { rejectFailure = reject; });
  const fail = () => rejectFailure(remote.connectionError());
  const close = async () => {
    if (closing) return;
    closing = true;
    await Promise.allSettled([local.close(), remote.close()]);
  };
  let finish;
  const ended = new Promise(resolve => { finish = resolve; });
  local.onerror = fail;
  remote.onerror = fail;
  local.onclose = finish;
  remote.onclose = () => { if (!closing) fail(); };
  local.onmessage = message => {
    if (message.method === 'initialize') initializeId = message.id;
    // Preserve JSON-RPC IDs and capabilities: the hosted server owns negotiation.
    remote.send(message).catch(fail);
  };
  remote.onmessage = message => {
    if (message.id === initializeId && message.result?.protocolVersion) {
      remote.setProtocolVersion(message.result.protocolVersion);
    }
    local.send(message).catch(fail);
  };
  const signal = () => finish();
  process.once('SIGINT', signal);
  process.once('SIGTERM', signal);
  const eof = () => finish();
  process.stdin.once('end', eof);
  try {
    await remote.start();
    await local.start();
    await Promise.race([ended, failure]);
  } catch { throw remote.connectionError(); }
  finally {
    process.removeListener('SIGINT', signal);
    process.removeListener('SIGTERM', signal);
    process.stdin.removeListener('end', eof);
    await close();
  }
}
