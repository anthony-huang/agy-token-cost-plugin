import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from '@modelcontextprotocol/ext-apps';

interface PricingRate {
  input: number;
  cache_read: number;
  output: number;
  display_name?: string;
  source?: 'custom' | 'synced' | 'builtin';
}

interface ModelBreakdown {
  model: string;
  model_label: string;
  rate_key: string;
  match_type: 'exact' | 'normalized' | 'substring' | 'default' | 'unrecorded';
  rate_source: 'custom' | 'synced' | 'builtin';
  steps: number;
  input_tokens: number;
  cache_read_tokens: number;
  output_tokens: number;
  cost_usd: number;
}

interface StepRow {
  step_index: number;
  created_at: string;
  model: string;
  model_label: string;
  rate_key: string;
  match_type: 'exact' | 'normalized' | 'substring' | 'default' | 'unrecorded';
  rate_source: 'custom' | 'synced' | 'builtin';
  input_tokens: number;
  cache_read_tokens: number;
  output_tokens: number;
  context_tokens: number;
  cost_usd: number;
  cumulative_cost_usd: number;
}

interface SelectedConversation {
  conversation_id: string;
  title: string;
  source: string;
  last_updated: string;
  step_count: number;
  input_tokens: number;
  cache_read_tokens: number;
  output_tokens: number;
  total_tokens: number;
  input_cost_usd: number;
  cache_cost_usd: number;
  output_cost_usd: number;
  total_cost_usd: number;
  has_fallback_rate: boolean;
  has_unrecorded_model: boolean;
  models: ModelBreakdown[];
  steps: StepRow[];
}

interface ConversationSummary {
  conversation_id: string;
  title: string;
  source: string;
  is_subagent: boolean;
  last_updated: string;
  step_count: number;
  input_tokens: number;
  cache_read_tokens: number;
  output_tokens: number;
  total_tokens: number;
  total_cost_usd: number;
  has_fallback_rate: boolean;
  has_unrecorded_model: boolean;
  models: string[];
}

interface UnmatchedModel {
  model: string;
  model_label: string;
  matched_rule: string;
  match_type: string;
  rates: PricingRate;
}

interface SyncStatus {
  source: string | null;
  fetched_at: string | null;
  count: number;
  error?: string | null;
}

interface UsagePayload {
  generated_at: string;
  selected_conversation_id: string | null;
  selected: SelectedConversation | null;
  conversations: ConversationSummary[];
  global_totals: {
    conversations: number;
    steps: number;
    input_tokens: number;
    cache_read_tokens: number;
    output_tokens: number;
    total_tokens: number;
    total_cost_usd: number;
  };
  global_models: ModelBreakdown[];
  unmatched_models: UnmatchedModel[];
  pricing: Record<string, PricingRate>;
  custom_pricing: Record<string, PricingRate>;
  synced_catalog: Record<string, PricingRate>;
  sync_status: SyncStatus;
}

const app = new App({ name: 'Token Cost', version: '0.2.0' }, {});

let state: UsagePayload | null = null;
let activeTab: 'steps' | 'sessions' | 'pricing' = 'steps';
let loading = true;
let statusMessage = '';
let statusError = false;
let showFullCatalog = false;

let draftCustom: Record<string, PricingRate> = {};
let addModelId = '';
let addInputRate = '1.50';
let addCacheRate = '0.075';
let addOutputRate = '7.50';

const rootEl = document.getElementById('root') as HTMLElement;

function esc(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function fmtInt(n: number): string {
  return Math.round(n || 0).toLocaleString();
}

function fmtUsd(n: number): string {
  const val = Number(n || 0);
  if (val > 0 && val < 0.0001) return '<$0.0001';
  if (val < 1) return `$${val.toFixed(4)}`;
  return `$${val.toFixed(2)}`;
}

function fmtTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function matchBadge(matchType: string, source: string): string {
  if (matchType === 'unrecorded') return '<span class="badge neutral">Model unrecorded</span>';
  if (source === 'custom') return '<span class="badge">Custom</span>';
  if (matchType === 'exact' || matchType === 'normalized') {
    return source === 'synced'
      ? '<span class="badge synced">Synced</span>'
      : '<span class="badge neutral">Built-in</span>';
  }
  if (matchType === 'substring') return '<span class="badge warn">Family match</span>';
  return '<span class="badge warn">Default fallback</span>';
}

function applyPayload(payload: UsagePayload | undefined): void {
  if (!payload) return;
  state = payload;
  draftCustom = JSON.parse(JSON.stringify(payload.custom_pricing || {}));
  loading = false;
  render();
}

async function refreshUsage(conversationId?: string): Promise<void> {
  loading = true;
  statusMessage = '';
  statusError = false;
  render();
  try {
    const res = await app.callServerTool({
      name: 'app_get_usage',
      arguments: conversationId ? { conversation_id: conversationId } : {},
    });
    applyPayload(res.structuredContent as UsagePayload | undefined);
  } catch (err) {
    loading = false;
    statusError = true;
    statusMessage = `Refresh failed: ${err instanceof Error ? err.message : String(err)}`;
    render();
  }
}

async function syncLatestRates(): Promise<void> {
  loading = true;
  statusMessage = '';
  statusError = false;
  render();
  try {
    const res = await app.callServerTool({
      name: 'app_sync_pricing',
      arguments: state?.selected_conversation_id
        ? { conversation_id: state.selected_conversation_id }
        : {},
    });
    const next = res.structuredContent as UsagePayload | undefined;
    if (next?.sync_status?.error) {
      statusError = true;
      statusMessage = `Sync warning: ${next.sync_status.error}`;
    } else {
      statusError = false;
      statusMessage = `Synced ${next?.sync_status?.count ?? 0} model rates.`;
    }
    applyPayload(next);
  } catch (err) {
    loading = false;
    statusError = true;
    statusMessage = `Sync failed: ${err instanceof Error ? err.message : String(err)}`;
    render();
  }
}

async function persistCustomPricing(): Promise<void> {
  loading = true;
  statusMessage = '';
  statusError = false;
  render();
  try {
    const res = await app.callServerTool({
      name: 'app_save_pricing',
      arguments: {
        pricing: draftCustom,
        conversation_id: state?.selected_conversation_id ?? undefined,
      },
    });
    statusError = false;
    statusMessage = 'Saved custom pricing rates.';
    applyPayload(res.structuredContent as UsagePayload | undefined);
  } catch (err) {
    loading = false;
    statusError = true;
    statusMessage = `Save failed: ${err instanceof Error ? err.message : String(err)}`;
    render();
  }
}

async function sendSummaryToChat(): Promise<void> {
  if (!state?.selected) return;
  const s = state.selected;
  const text =
    `Token cost estimate for "${s.title}" (${s.conversation_id.slice(0, 8)}): ` +
    `${fmtUsd(s.total_cost_usd)} across ${s.step_count} steps ` +
    `(${fmtInt(s.input_tokens)} uncached input, ${fmtInt(s.cache_read_tokens)} cache read, ${fmtInt(s.output_tokens)} output tokens).`;
  await app.sendMessage({
    role: 'user',
    content: [{ type: 'text', text }],
  });
}

function render(): void {
  const caps = app.getHostCapabilities();
  const canMessage = Boolean((caps as Record<string, unknown> | undefined)?.message);

  if (!state) {
    rootEl.innerHTML = `
      <div class="app">
        <div class="empty-state">${loading ? 'Loading local transcript token counts…' : esc(statusMessage || 'No transcript data loaded yet.')}</div>
      </div>
    `;
    return;
  }

  const sel = state.selected;
  const gt = state.global_totals;
  const sync = state.sync_status;
  const unmatched = state.unmatched_models || [];

  const cacheHitPct =
    sel && sel.input_tokens + sel.cache_read_tokens > 0
      ? Math.round((sel.cache_read_tokens / (sel.input_tokens + sel.cache_read_tokens)) * 100)
      : 0;

  const optionsHtml = state.conversations
    .map((c) => {
      const selectedAttr = c.conversation_id === state?.selected_conversation_id ? 'selected' : '';
      const prefix = c.is_subagent ? '↳ ' : '';
      return `<option value="${esc(c.conversation_id)}" ${selectedAttr}>${esc(prefix + c.title)} (${fmtUsd(c.total_cost_usd)})</option>`;
    })
    .join('');

  const stepsRowsHtml = sel
    ? sel.steps
        .map(
          (st) => `
        <tr>
          <th scope="row">#${st.step_index}</th>
          <td data-label="Model">${esc(st.model_label)} ${matchBadge(st.match_type, st.rate_source)}</td>
          <td class="num" data-label="Uncached In">${fmtInt(st.input_tokens)}</td>
          <td class="num" data-label="Cache Read">${fmtInt(st.cache_read_tokens)}</td>
          <td class="num" data-label="Output">${fmtInt(st.output_tokens)}</td>
          <td class="num" data-label="Step Cost">${fmtUsd(st.cost_usd)}</td>
          <td class="num" data-label="Cumulative">${fmtUsd(st.cumulative_cost_usd)}</td>
        </tr>`
        )
        .join('')
    : '';

  const sessionsRowsHtml = state.conversations
    .map((c) => {
      const isActive = c.conversation_id === state?.selected_conversation_id;
      return `
        <tr class="clickable ${isActive ? 'active-row' : ''}" data-conv-id="${esc(c.conversation_id)}">
          <td>
            <span class="session-title" title="${esc(c.title)}">${c.is_subagent ? '↳ ' : ''}${esc(c.title)}</span>
            ${c.has_fallback_rate ? ' <span class="badge warn">Fallback rate</span>' : c.has_unrecorded_model ? ' <span class="badge neutral">Legacy · Model unrecorded</span>' : ''}
          </td>
          <td>${esc(c.source)}</td>
          <td class="num">${c.step_count}</td>
          <td class="num">${fmtInt(c.input_tokens)}</td>
          <td class="num">${fmtInt(c.cache_read_tokens)}</td>
          <td class="num">${fmtInt(c.output_tokens)}</td>
          <td class="num">${fmtUsd(c.total_cost_usd)}</td>
          <td>${esc(fmtTime(c.last_updated))}</td>
        </tr>`;
    })
    .join('');

  const displayCatalog = showFullCatalog ? state.synced_catalog : state.pricing;
  const catalogEntries = Object.entries(displayCatalog).sort(([a], [b]) => a.localeCompare(b));
  const fullCount = Object.keys(state.synced_catalog || {}).length;

  const pricingRowsHtml = catalogEntries
    .map(([key, rate]) => {
      const isCustom = Boolean(draftCustom[key]);
      const effective = draftCustom[key] ?? rate;
      const sourceBadge = isCustom
        ? '<span class="badge">Custom</span>'
        : rate.source === 'synced'
          ? '<span class="badge synced">Synced</span>'
          : '<span class="badge neutral">Built-in</span>';
      return `
      <tr>
        <td>
          <code>${esc(key)}</code>
          ${rate.display_name ? `<div class="kpi-sub">${esc(rate.display_name)}</div>` : ''}
        </td>
        <td>${sourceBadge}</td>
        <td class="num"><input class="num-input" type="number" step="0.001" min="0" data-rate-key="${esc(key)}" data-rate-field="input" value="${effective.input}"></td>
        <td class="num"><input class="num-input" type="number" step="0.001" min="0" data-rate-key="${esc(key)}" data-rate-field="cache_read" value="${effective.cache_read}"></td>
        <td class="num"><input class="num-input" type="number" step="0.001" min="0" data-rate-key="${esc(key)}" data-rate-field="output" value="${effective.output}"></td>
        <td>
          ${isCustom ? `<button class="small" type="button" data-reset-key="${esc(key)}">Reset</button>` : ''}
        </td>
      </tr>`;
    })
    .join('');

  const unmatchedBannerHtml =
    unmatched.length > 0
      ? `
      <div class="banner-warn">
        <span>
          <strong>Unmapped models detected:</strong>
          ${unmatched.map((u) => `<code>${esc(u.model)}</code> (using <code>${esc(u.matched_rule)}</code>)`).join(', ')}
        </span>
        <div class="controls">
          ${unmatched
            .map(
              (u) =>
                `<button class="small" type="button" data-prefill-model="${esc(u.model)}" data-prefill-in="${u.rates.input}" data-prefill-cache="${u.rates.cache_read}" data-prefill-out="${u.rates.output}">Set rate for ${esc(u.model)}</button>`
            )
            .join('')}
        </div>
      </div>`
      : '';

  rootEl.innerHTML = `
    <div class="app">
      <header class="header">
        <div class="title-group">
          <div class="title-row">
            <h1>Token Cost</h1>
            <span class="badge">${gt.conversations} sessions · ${fmtUsd(gt.total_cost_usd)} total</span>
            ${sync.count > 0 ? `<span class="badge synced">Catalog: ${sync.count} models</span>` : ''}
            ${sel?.has_fallback_rate ? '<button id="jump-pricing-btn" class="small" type="button">Fallback rate used · Review</button>' : sel?.has_unrecorded_model ? '<span class="badge neutral">Legacy steps lack model name</span>' : ''}
          </div>
          <div class="subtitle">${
            sel
              ? `${esc(sel.title)} · ${esc(sel.models.map((m) => m.model_label).join(', '))} · Updated ${esc(fmtTime(sel.last_updated))}`
              : 'No local transcript logs found'
          }</div>
        </div>
        <div class="controls">
          <select id="conv-select" aria-label="Select conversation">
            ${optionsHtml}
          </select>
          <button id="refresh-btn" type="button" ${loading ? 'disabled' : ''}>${loading ? 'Refreshing…' : 'Refresh'}</button>
          ${canMessage && sel ? '<button id="share-btn" type="button">Send to chat</button>' : ''}
        </div>
      </header>

      ${
        sel
          ? `
        <section class="kpi-grid" aria-label="Selected session totals">
          <div class="kpi-card">
            <span class="kpi-label">API-Equivalent Cost</span>
            <span class="kpi-value">${fmtUsd(sel.total_cost_usd)}</span>
            <span class="kpi-sub">In ${fmtUsd(sel.input_cost_usd)} · Cache ${fmtUsd(sel.cache_cost_usd)} · Out ${fmtUsd(sel.output_cost_usd)}</span>
          </div>
          <div class="kpi-card">
            <span class="kpi-label">Uncached Input</span>
            <span class="kpi-value">${fmtInt(sel.input_tokens)}</span>
            <span class="kpi-sub">${sel.step_count} logged steps</span>
          </div>
          <div class="kpi-card">
            <span class="kpi-label">Cache Read</span>
            <span class="kpi-value">${fmtInt(sel.cache_read_tokens)}</span>
            <span class="kpi-sub">${cacheHitPct}% prompt cache hit</span>
          </div>
          <div class="kpi-card">
            <span class="kpi-label">Output Tokens</span>
            <span class="kpi-value">${fmtInt(sel.output_tokens)}</span>
            <span class="kpi-sub">${fmtInt(sel.total_tokens)} total tokens</span>
          </div>
        </section>
      `
          : '<div class="empty-state">No completed steps with token counts yet in local transcripts.</div>'
      }

      <div class="tabs">
        <div class="tablist" role="tablist" aria-label="Token cost views">
          <button type="button" role="tab" id="tab-steps" aria-selected="${activeTab === 'steps'}">Session Steps</button>
          <button type="button" role="tab" id="tab-sessions" aria-selected="${activeTab === 'sessions'}">All Sessions (${gt.conversations})</button>
          <button type="button" role="tab" id="tab-pricing" aria-selected="${activeTab === 'pricing'}">Pricing Rates${unmatched.length ? ` (${unmatched.length}!)` : ''}</button>
        </div>

        <div role="tabpanel" aria-labelledby="tab-steps" ${activeTab !== 'steps' ? 'hidden' : ''}>
          <div class="panel-body">
            ${
              sel
                ? `
              <div tabindex="0" role="region" aria-labelledby="steps-caption" class="table-wrapper responsive-steps">
                <table>
                  <caption id="steps-caption" class="sr-only">Per-step token counts and cost</caption>
                  <thead>
                    <tr>
                      <th>Step</th>
                      <th>Model</th>
                      <th class="num">Uncached In</th>
                      <th class="num">Cache Read</th>
                      <th class="num">Output</th>
                      <th class="num">Step Cost</th>
                      <th class="num">Cumulative</th>
                    </tr>
                  </thead>
                  <tbody>${stepsRowsHtml}</tbody>
                </table>
              </div>`
                : ''
            }
            <div class="note">
              Counts come from completed <code>PLANNER_RESPONSE</code> entries in <code>transcript.jsonl</code>. Rates resolve in order: Custom override → Synced catalog (<code>models.dev</code>, reasoning suffixes normalized) → Built-in fallback.
            </div>
          </div>
        </div>

        <div role="tabpanel" aria-labelledby="tab-sessions" ${activeTab !== 'sessions' ? 'hidden' : ''}>
          <div class="panel-body">
            <div tabindex="0" role="region" aria-labelledby="sessions-caption" class="table-wrapper">
              <table>
                <caption id="sessions-caption" class="sr-only">All local Antigravity sessions sorted by recent activity</caption>
                <thead>
                  <tr>
                    <th>Session</th>
                    <th>Source</th>
                    <th class="num">Steps</th>
                    <th class="num">Uncached In</th>
                    <th class="num">Cache Read</th>
                    <th class="num">Output</th>
                    <th class="num">Est. Cost</th>
                    <th>Updated</th>
                  </tr>
                </thead>
                <tbody>${sessionsRowsHtml}</tbody>
              </table>
            </div>
          </div>
        </div>

        <div role="tabpanel" aria-labelledby="tab-pricing" ${activeTab !== 'pricing' ? 'hidden' : ''}>
          <div class="panel-body">
            ${unmatchedBannerHtml}

            <div class="pricing-actions">
              <span class="subtitle">
                ${sync.fetched_at ? `Last synced: ${esc(fmtTime(sync.fetched_at))} (${sync.count} models)` : 'Using built-in fallback rates (not synced yet)'}
              </span>
              <div class="controls">
                ${statusMessage ? `<span class="${statusError ? 'status-err' : 'status-msg'}">${esc(statusMessage)}</span>` : ''}
                <button id="toggle-catalog-btn" type="button">${showFullCatalog ? 'Show Active Only' : `Show Full Catalog (${fullCount})`}</button>
                <button id="sync-rates-btn" type="button" ${loading ? 'disabled' : ''}>Sync Latest Rates</button>
                <button id="save-pricing-btn" class="primary" type="button" ${loading ? 'disabled' : ''}>Save Overrides</button>
              </div>
            </div>

            <div class="add-rule-form">
              <div class="field">
                <label for="add-model-id">Add / Override Model ID</label>
                <input id="add-model-id" class="text-input" type="text" placeholder="e.g. gemini-5-pro" value="${esc(addModelId)}">
              </div>
              <div class="field">
                <label for="add-in-rate">Input ($/1M)</label>
                <input id="add-in-rate" class="num-input" type="number" step="0.001" min="0" value="${esc(addInputRate)}">
              </div>
              <div class="field">
                <label for="add-cache-rate">Cache ($/1M)</label>
                <input id="add-cache-rate" class="num-input" type="number" step="0.001" min="0" value="${esc(addCacheRate)}">
              </div>
              <div class="field">
                <label for="add-out-rate">Output ($/1M)</label>
                <input id="add-out-rate" class="num-input" type="number" step="0.001" min="0" value="${esc(addOutputRate)}">
              </div>
              <button id="add-rule-btn" class="primary" type="button" ${loading ? 'disabled' : ''}>Add & Save</button>
            </div>

            <div tabindex="0" role="region" aria-labelledby="pricing-caption" class="table-wrapper">
              <table>
                <caption id="pricing-caption" class="sr-only">Model pricing rates per million tokens</caption>
                <thead>
                  <tr>
                    <th>Model / Pattern</th>
                    <th>Source</th>
                    <th class="num">Input ($/1M)</th>
                    <th class="num">Cache Read ($/1M)</th>
                    <th class="num">Output ($/1M)</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>${pricingRowsHtml}</tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  document.getElementById('conv-select')?.addEventListener('change', (e) => {
    const val = (e.target as HTMLSelectElement).value;
    void refreshUsage(val);
  });

  document.getElementById('refresh-btn')?.addEventListener('click', () => {
    void refreshUsage(state?.selected_conversation_id ?? undefined);
  });

  document.getElementById('share-btn')?.addEventListener('click', () => {
    void sendSummaryToChat();
  });

  document.getElementById('jump-pricing-btn')?.addEventListener('click', () => {
    activeTab = 'pricing';
    render();
  });

  const tabIds: Array<['steps' | 'sessions' | 'pricing', string]> = [
    ['steps', 'tab-steps'],
    ['sessions', 'tab-sessions'],
    ['pricing', 'tab-pricing'],
  ];
  for (const [tabKey, elId] of tabIds) {
    document.getElementById(elId)?.addEventListener('click', () => {
      activeTab = tabKey;
      render();
    });
  }

  document.querySelectorAll<HTMLTableRowElement>('tr[data-conv-id]').forEach((row) => {
    row.addEventListener('click', () => {
      const id = row.dataset.convId;
      if (id) {
        activeTab = 'steps';
        void refreshUsage(id);
      }
    });
  });

  document.querySelectorAll<HTMLInputElement>('input[data-rate-key]').forEach((input) => {
    input.addEventListener('change', () => {
      const key = input.dataset.rateKey!;
      const field = input.dataset.rateField as 'input' | 'cache_read' | 'output';
      const num = Math.max(0, Number.parseFloat(input.value) || 0);
      const base = draftCustom[key] ?? displayCatalog[key] ?? { input: 1.5, cache_read: 0.075, output: 7.5 };
      draftCustom[key] = {
        input: base.input,
        cache_read: base.cache_read,
        output: base.output,
      };
      draftCustom[key][field] = num;
    });
  });

  document.querySelectorAll<HTMLButtonElement>('button[data-reset-key]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const key = btn.dataset.resetKey!;
      delete draftCustom[key];
      void persistCustomPricing();
    });
  });

  document.querySelectorAll<HTMLButtonElement>('button[data-prefill-model]').forEach((btn) => {
    btn.addEventListener('click', () => {
      addModelId = btn.dataset.prefillModel || '';
      addInputRate = btn.dataset.prefillIn || '1.50';
      addCacheRate = btn.dataset.prefillCache || '0.075';
      addOutputRate = btn.dataset.prefillOut || '7.50';
      activeTab = 'pricing';
      render();
    });
  });

  document.getElementById('toggle-catalog-btn')?.addEventListener('click', () => {
    showFullCatalog = !showFullCatalog;
    render();
  });

  document.getElementById('sync-rates-btn')?.addEventListener('click', () => {
    void syncLatestRates();
  });

  document.getElementById('save-pricing-btn')?.addEventListener('click', () => {
    void persistCustomPricing();
  });

  document.getElementById('add-model-id')?.addEventListener('input', (e) => {
    addModelId = (e.target as HTMLInputElement).value;
  });
  document.getElementById('add-in-rate')?.addEventListener('input', (e) => {
    addInputRate = (e.target as HTMLInputElement).value;
  });
  document.getElementById('add-cache-rate')?.addEventListener('input', (e) => {
    addCacheRate = (e.target as HTMLInputElement).value;
  });
  document.getElementById('add-out-rate')?.addEventListener('input', (e) => {
    addOutputRate = (e.target as HTMLInputElement).value;
  });

  document.getElementById('add-rule-btn')?.addEventListener('click', () => {
    const key = addModelId.trim().toLowerCase();
    if (!key) {
      statusError = true;
      statusMessage = 'Enter a model ID or pattern first.';
      render();
      return;
    }
    draftCustom[key] = {
      input: Math.max(0, Number.parseFloat(addInputRate) || 0),
      cache_read: Math.max(0, Number.parseFloat(addCacheRate) || 0),
      output: Math.max(0, Number.parseFloat(addOutputRate) || 0),
    };
    addModelId = '';
    void persistCustomPricing();
  });
}

// Register handlers BEFORE connect() so no notification is missed.
app.ontoolinput = () => {
  loading = true;
  render();
};

app.ontoolresult = (result) => {
  applyPayload(result.structuredContent as UsagePayload | undefined);
};

app.onhostcontextchanged = (ctx) => {
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
};

async function init(): Promise<void> {
  render();
  await app.connect();
  const ctx = app.getHostContext();
  if (ctx?.theme) applyDocumentTheme(ctx.theme);
  if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
  if (!state) {
    await refreshUsage();
  }
}

void init();
