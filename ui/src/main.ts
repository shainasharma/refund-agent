interface Intent {
  intent: 'refund' | 'other';
  order_id?: string | null;
  reason?: string | null;
  amount?: string | number | null;
}

interface Decision {
  eligible: boolean;
  requires_approval: boolean;
  amount: string | number;
  reason: string;
}

interface Workflow {
  id: string;
  customer_id: string;
  status: 'received' | 'needs_info' | 'denied' | 'pending_approval' | 'refunded' | 'rejected' | 'error';
  message: string;
  detail: string;
  intent?: Intent | null;
  decision?: Decision | null;
  refund_id?: string | null;
  created_at: string;
  updated_at: string;
}

interface AuditEntry {
  id: number;
  workflow_id: string;
  event: string;
  payload: Record<string, unknown>;
  created_at: string;
}

const $ = <T extends HTMLElement>(selector: string): T => {
  const element = document.querySelector<T>(selector);
  if (!element) throw new Error(`Missing UI element: ${selector}`);
  return element;
};

const form = $('#requestForm') as HTMLFormElement;
const submitButton = $('#submitBtn') as HTMLButtonElement;
let activeWorkflow: Workflow | null = null;
let toastTimer: number | undefined;

$('#today').textContent = new Intl.DateTimeFormat(undefined, {
  weekday: 'short', month: 'short', day: 'numeric',
}).format(new Date());

$('#message').addEventListener('input', (event: Event) => {
  const input = event.currentTarget as HTMLTextAreaElement;
  $('#count').textContent = `${input.value.length} / 2000`;
});

function toast(message: string, error = false): void {
  const element = $('#toast');
  element.textContent = message;
  element.classList.toggle('error', error);
  element.classList.add('show');
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => element.classList.remove('show'), 3000);
}

function money(value: string | number | null | undefined): string {
  if (value == null) return '—';
  return new Intl.NumberFormat(undefined, { style: 'currency', currency: 'USD' }).format(Number(value));
}

function date(value: string | undefined): string {
  if (!value) return '';
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : new Intl.DateTimeFormat(undefined, {
    month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
  }).format(parsed);
}

function safe(value: unknown): string {
  const escaped: Record<string, string> = {
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  };
  return String(value ?? '').replace(/[&<>"']/g, character => escaped[character] ?? character);
}

async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(path, options);
  let data: Record<string, unknown> = {};
  try { data = await response.json() as Record<string, unknown>; } catch { /* Empty response body. */ }
  if (!response.ok) throw new Error(String(data.detail ?? `Request failed (${response.status})`));
  return data as T;
}

function showWorkflow(workflow: Workflow): void {
  activeWorkflow = workflow;
  ($('#workflowLookup') as HTMLInputElement).value = workflow.id;
  const status = safe(workflow.status);
  const needsReview = workflow.status === 'pending_approval';
  const intentLine = workflow.intent?.reason
    ? ` <span style="color:#828b98">· ${safe(workflow.intent.reason)}</span>` : '';
  const actions = needsReview
    ? '<div class="actions"><button class="primary" id="approveBtn">Approve refund</button><button class="secondary danger" id="rejectBtn">Reject</button></div><div class="reviewnote">Approval is recorded with the reviewer name “human”.</div>'
    : '';

  $('#resultContent').className = 'resultbody';
  $('#resultContent').innerHTML = `<div class="resulttop"><span class="badge ${status}">${status.replace(/_/g, ' ')}</span><span class="workflowid">${safe(workflow.id)}</span></div><p class="detail">${safe(workflow.detail)}${intentLine}</p><div class="facts"><div class="fact"><span>Order</span><strong>${safe(workflow.intent?.order_id || 'Not identified')}</strong></div><div class="fact"><span>Refund amount</span><strong>${money(workflow.decision?.amount)}</strong></div></div>${actions}`;

  if (needsReview) {
    $('#approveBtn').addEventListener('click', () => transition('approve'));
    $('#rejectBtn').addEventListener('click', () => transition('reject'));
  }
  void loadAudit(workflow.id);
}

async function loadAudit(workflowId: string): Promise<void> {
  try {
    const entries = await api<AuditEntry[]>(`/v1/refund-requests/${encodeURIComponent(workflowId)}/audit`);
    $('#eventCount').textContent = `${entries.length} event${entries.length === 1 ? '' : 's'}`;
    if (!entries.length) {
      $('#auditContent').className = 'auditempty';
      $('#auditContent').textContent = 'No audit events found.';
      return;
    }
    $('#auditContent').className = 'timeline';
    $('#auditContent').innerHTML = entries.map(entry => `<div class="event"><div class="eventdot"><svg viewBox="0 0 12 12"><path d="m2 6 2.5 2.5L10 3"/></svg></div><div><div class="eventtitle">${safe(entry.event.replace(/_/g, ' '))}</div><div class="eventtime">${safe(date(entry.created_at))}</div></div></div>`).join('');
  } catch {
    $('#auditContent').className = 'auditempty';
    $('#auditContent').textContent = 'Could not load activity for this request.';
  }
}

async function transition(action: 'approve' | 'reject'): Promise<void> {
  if (!activeWorkflow) return;
  try {
    const body = action === 'reject'
      ? { approver: 'human', reason: 'rejected_by_reviewer' }
      : { approver: 'human' };
    const updated = await api<Workflow>(`/v1/refund-requests/${encodeURIComponent(activeWorkflow.id)}/${action}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    showWorkflow(updated);
    toast(action === 'approve' ? 'Refund approved and processed.' : 'Request rejected.');
  } catch (error) {
    toast(error instanceof Error ? error.message : 'Could not update request.', true);
  }
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  const customer = ($('#customer') as HTMLInputElement).value.trim();
  const message = ($('#message') as HTMLTextAreaElement).value.trim();
  if (!customer || !message) return;
  submitButton.disabled = true;
  submitButton.querySelector('span')!.textContent = 'Checking request…';
  form.classList.add('loading');
  try {
    const workflow = await api<Workflow>('/v1/refund-requests', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Idempotency-Key': crypto.randomUUID() },
      body: JSON.stringify({ customer_id: customer, message }),
    });
    showWorkflow(workflow);
    toast('Request checked successfully.');
  } catch (error) {
    toast(error instanceof Error ? error.message : 'Could not submit request.', true);
  } finally {
    submitButton.disabled = false;
    submitButton.querySelector('span')!.textContent = 'Check refund eligibility';
    form.classList.remove('loading');
  }
});

async function lookup(): Promise<void> {
  const workflowId = ($('#workflowLookup') as HTMLInputElement).value.trim();
  if (!workflowId) { toast('Enter a workflow ID to open.', true); return; }
  try {
    const workflow = await api<Workflow>(`/v1/refund-requests/${encodeURIComponent(workflowId)}`);
    showWorkflow(workflow);
    toast('Request opened.');
  } catch (error) {
    toast(error instanceof Error ? error.message : 'Could not open request.', true);
  }
}

$('#lookupBtn').addEventListener('click', () => void lookup());
$('#workflowLookup').addEventListener('keydown', event => {
  if (event.key === 'Enter') { event.preventDefault(); void lookup(); }
});

fetch('/health').then(response => {
  if (!response.ok) throw new Error('API unavailable');
  $('.health').innerHTML = '<i class="dot"></i><span>API connected</span>';
}).catch(() => {
  $('.health').innerHTML = '<i class="dot" style="background:#d89b42;box-shadow:0 0 0 3px #fff1dc"></i><span>API unavailable</span>';
});
