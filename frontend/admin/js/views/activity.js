import { api } from '../api.js';
import { bindStoreFilter } from '../components.js';
import { $, esc, formatDate } from '../util.js';

const ACTION_LABELS = {
  'order.deleted': 'Order deleted',
  'order.updated': 'Order updated',
  'settings.updated': 'Settings updated',
  'secret.rotated': 'Secret rotated',
};

export async function loadActivity() {
  const root = $('#view-activity');
  const data = await api('/activity');
  const rows = data.data;

  root.innerHTML = `
    <div class="toolbar-range"><select data-role="store-filter" aria-label="Filter by store"></select></div>
    <div class="card flush">
      <div class="table-wrap"><table>
        <thead><tr><th>When</th><th>Action</th><th>Target</th><th>Detail</th><th>IP</th></tr></thead>
        <tbody id="activity-body"></tbody>
      </table></div>
      ${rows.length ? '' : '<div class="empty-inline">No activity recorded yet.</div>'}
    </div>
    <p class="muted" style="font-size:13px">A permanent record of destructive and sensitive admin actions — order deletions, settings changes and secret rotations — kept even after the thing it was about (e.g. a deleted order) is gone.</p>`;

  $('#activity-body').innerHTML = rows
    .map(
      (r) => `
      <tr>
        <td>${esc(formatDate(r.created_at))}</td>
        <td>${esc(ACTION_LABELS[r.action] ?? r.action)}</td>
        <td>${esc(r.target) || '—'}</td>
        <td>${esc(r.detail) || '—'}</td>
        <td style="font-family:var(--font-mono);font-size:12.5px">${esc(r.ip) || '—'}</td>
      </tr>`,
    )
    .join('');

  const storeSelect = $('[data-role=store-filter]', root);
  if (storeSelect) bindStoreFilter(storeSelect, loadActivity);
}
