import {getFlags, setFlags} from './api.js';
import {errorLabel} from './errors.js';

const flag = 'ENABLE_URGENT_PREEMPT';
const admin = '教务处管理员';
const mode = document.getElementById('urgent-mode');
const role = document.getElementById('urgent-role');
const status = document.getElementById('urgent-status');
const form = document.getElementById('booking-form');
const editor = document.getElementById('booking-dialog');
const priority = document.getElementById('booking-priority');
const panel = document.getElementById('preempt-confirmation');
const urgent = form.elements.urgent;
const reason = form.elements.preempt_reason;
const submit = form.querySelector('[type="submit"]');
let savedMode = 'off';
let loading = true;
let attemptedForm;

function resetConfirmation() {
  panel.hidden = true;
  reason.disabled = true;
  reason.required = false;
  reason.value = '';
  reason.setCustomValidity('');
  submit.textContent = '提交预约';
}

function syncAccess() {
  const allowed = !loading && (savedMode === 'all' || (savedMode === 'canary' && role.value === admin));
  priority.hidden = !allowed;
  if (!allowed) {
    urgent.checked = false;
    resetConfirmation();
  }
}

async function refreshFlag(nextMode) {
  loading = true;
  mode.disabled = true;
  syncAccess();
  try {
    const flags = nextMode === undefined ? await getFlags() : await setFlags({[flag]: nextMode});
    savedMode = flags[flag];
    status.textContent = nextMode === undefined ? '' : '模拟灰度已保存。';
  } catch (error) {
    // A failed request can leave the actual mode unknown. Keep urgent creation hidden.
    savedMode = 'off';
    status.textContent = errorLabel(error);
  } finally {
    mode.value = savedMode;
    mode.disabled = false;
    loading = false;
    syncAccess();
  }
}

function bookingFingerprint() {
  const fields = new FormData(form);
  fields.delete('preempt_reason');
  return JSON.stringify([role.value, ...fields]);
}

mode.addEventListener('change', () => refreshFlag(mode.value));
role.addEventListener('change', syncAccess);

document.addEventListener('booking:editor-open', () => {
  attemptedForm = undefined;
  resetConfirmation();
  syncAccess();
});

form.addEventListener('input', event => {
  if (event.target !== reason) {
    if (!panel.hidden) document.getElementById('booking-error').replaceChildren();
    attemptedForm = undefined;
    resetConfirmation();
  } else {
    reason.setCustomValidity(reason.value.trim() ? '' : '请填写有效的抢占原因。');
  }
});

document.addEventListener('booking:before-submit', ({detail: {payload}}) => {
  if (priority.hidden || !urgent.checked) return;
  payload.priority = 'urgent';
  payload.role = role.value;
  const currentForm = bookingFingerprint();
  if (!panel.hidden && attemptedForm === currentForm) {
    payload.confirm_preempt = true;
    payload.preempt_reason = reason.value.trim();
  }
  attemptedForm = currentForm;
});

document.addEventListener('booking:error', ({detail: {error}}) => {
  if (error.code === 'FEATURE_DISABLED') refreshFlag();
  if (error.code !== 'PREEMPT_CONFIRM_REQUIRED' || !editor.open ||
      !urgent.checked || attemptedForm !== bookingFingerprint()) return;
  panel.hidden = false;
  reason.disabled = false;
  reason.required = true;
  submit.textContent = '确认抢占';
  reason.focus();
});

refreshFlag();
