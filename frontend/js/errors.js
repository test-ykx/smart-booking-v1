import {intervalLabel} from './time.js';

export function escapeHtml(value) {
  const entities = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'};
  return String(value ?? '').replace(/[&<>"']/g, character => entities[character]);
}

export function errorLabel(error) {
  return error.code ? `${error.code} · ${error.message}` : '连接失败，请稍后重试。';
}

export function showBookingError(element, error) {
  element.textContent = errorLabel(error);
  if (!Array.isArray(error.details?.conflicts)) return;
  const list = document.createElement('ul');
  for (const conflict of error.details.conflicts) {
    const item = document.createElement('li');
    item.textContent = `${intervalLabel(conflict)} ${conflict.title}`;
    list.append(item);
  }
  element.append(list);
}
