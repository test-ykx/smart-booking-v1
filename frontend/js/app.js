import './urgent-preempt.js';
import './booking-query.js';
import * as api from './api.js';
import {errorLabel, escapeHtml, showBookingError} from './errors.js';
import {intervalLabel, localDate, localMinute, localTime, schedulePosition} from './time.js';

const get = id => document.getElementById(id);
const scheduleDate = get('schedule-date');
const bookingForm = get('booking-form');
const bookingDialog = get('booking-dialog');
const cancelDialog = get('cancel-dialog');
const organizerInput = get('my-organizer');
const statusLabels = {active: '有效', cancelled: '已取消', preempted: '已被抢占'};
let venues = [];
let selectedVenue;
let myBookings = [];
let cancelTarget;
let scheduleRequest = 0;
let myRequest = 0;

function emit(name, detail) {
  document.dispatchEvent(new CustomEvent(`booking:${name}`, {detail}));
}

function pageStatus(message, failure = false) {
  get('page-status').textContent = message;
  get('page-status').classList.toggle('failure', failure);
}

function buttonVenue() {
  get('venues').innerHTML = venues.map(venue => `<button type="button" class="venue-card" data-venue="${escapeHtml(venue.id)}"
    aria-pressed="${venue.id === selectedVenue}"><strong>${escapeHtml(venue.name)}</strong><span>${escapeHtml(venue.capacity)} 人</span></button>`).join('');
}

function statusBadge(status) {
  return `<span class="badge">${escapeHtml(statusLabels[status] ?? status)}</span>`;
}

function bookingStatus(booking) {
  const badge = statusBadge(booking.status);
  if (booking.status !== 'preempted') return badge;
  return `${badge}<small class="preempt-audit">原因：${escapeHtml(booking.preempt_reason)} · 高优预约 #${escapeHtml(booking.preempted_by)}</small>`;
}

async function loadSchedule() {
  const requestId = ++scheduleRequest;
  const rows = get('schedule-rows');
  const venue = venues.find(item => item.id === selectedVenue);
  get('selected-venue').textContent = venue?.name || '当日预约';
  get('active-count').textContent = '';
  get('day-track').replaceChildren();
  rows.innerHTML = '<tr><td colspan="4" class="empty">正在载入排期…</td></tr>';
  try {
    const {items} = await api.listBookings({venue_id: selectedVenue, date: scheduleDate.value});
    if (requestId !== scheduleRequest) return;
    const active = items.filter(item => item.status === 'active');
    get('active-count').textContent = `${active.length} 条有效预约`;
    get('day-track').innerHTML = active.map(item => {
      const left = schedulePosition(item.start_at);
      const width = schedulePosition(item.end_at) - left;
      return `<span style="left:${escapeHtml(left)}%;width:${escapeHtml(width)}%" title="${escapeHtml(`${intervalLabel(item)} ${item.title}`)}">${escapeHtml(item.title)}</span>`;
    }).join('');
    rows.innerHTML = items.map(item => `<tr class="${item.status === 'active' ? '' : 'history'}">
      <td>${escapeHtml(intervalLabel(item))}</td><td>${escapeHtml(item.title)}</td><td>${escapeHtml(item.organizer)}</td>
      <td>${bookingStatus(item)}</td></tr>`).join('') || '<tr><td colspan="4" class="empty">此场地当天暂无预约。</td></tr>';
  } catch (error) {
    if (requestId !== scheduleRequest) return;
    rows.innerHTML = '<tr><td colspan="4" class="empty">排期载入失败。</td></tr>';
    pageStatus(errorLabel(error), true);
  }
}

async function loadMyBookings() {
  const requestId = ++myRequest;
  const query = {organizer: organizerInput.value.trim()};
  emit('query', query);
  const rows = get('my-bookings-rows');
  myBookings = [];
  rows.innerHTML = '<tr><td colspan="5" class="empty">正在载入预约…</td></tr>';
  try {
    const {items} = await api.listBookings(query);
    if (requestId !== myRequest) return;
    myBookings = items;
    rows.innerHTML = items.map(item => {
      const venue = venues.find(candidate => candidate.id === item.venue_id);
      const action = item.status === 'active' ? `<button type="button" data-cancel="${escapeHtml(item.id)}" aria-label="取消${escapeHtml(item.title)}">取消预约</button>` : '—';
      return `<tr class="${item.status === 'active' ? '' : 'history'}"><td><strong>${escapeHtml(item.title)}</strong><br><small>${escapeHtml(item.organizer)}</small></td>
        <td>${escapeHtml(venue?.name)}</td><td>${escapeHtml(localDate(item.start_at))}<br><small>${escapeHtml(intervalLabel(item))}</small></td>
        <td>${bookingStatus(item)}</td><td>${action}</td></tr>`;
    }).join('') || '<tr><td colspan="5" class="empty">没有匹配的预约。</td></tr>';
  } catch (error) {
    if (requestId !== myRequest) return;
    rows.innerHTML = '<tr><td colspan="5" class="empty">预约载入失败。</td></tr>';
    pageStatus(errorLabel(error), true);
  }
}

function refresh() {
  return Promise.all([loadSchedule(), loadMyBookings()]);
}

function openBooking() {
  bookingForm.reset();
  get('booking-error').replaceChildren();
  bookingForm.elements.venue_id.value = selectedVenue;
  bookingForm.elements.organizer.value = organizerInput.value;
  bookingForm.elements.date.value = scheduleDate.value;
  emit('editor-open', {form: bookingForm});
  bookingDialog.showModal();
}

function useSuggestion(suggestion) {
  bookingForm.elements.venue_id.value = suggestion.venue_id;
  bookingForm.elements.date.value = localDate(suggestion.start_at);
  bookingForm.elements.start.value = localTime(suggestion.start_at);
  bookingForm.elements.end.value = localTime(suggestion.end_at);
  bookingForm.requestSubmit();
}

async function saveBooking(event) {
  event.preventDefault();
  const submit = bookingForm.querySelector('[type=submit]');
  if (submit.disabled) return;
  const data = new FormData(bookingForm);
  const payload = {
    venue_id: Number(data.get('venue_id')), title: data.get('title'), organizer: data.get('organizer'),
    attendees: Number(data.get('attendees')), start_at: localMinute(data.get('date'), data.get('start')),
    end_at: localMinute(data.get('date'), data.get('end')),
  };
  emit('before-submit', {payload, form: bookingForm});
  submit.disabled = true;
  const errorBox = get('booking-error');
  errorBox.replaceChildren();
  try {
    const booking = await api.createBooking(payload);
    bookingDialog.close();
    scheduleDate.value = localDate(booking.start_at);
    organizerInput.value = booking.organizer;
    selectedVenue = booking.venue_id;
    buttonVenue();
    pageStatus(`预约成功 · ${booking.title}`);
    await refresh();
  } catch (error) {
    showBookingError(errorBox, error);
    emit('error', {error, useSuggestion, form: bookingForm});
  } finally {
    submit.disabled = false;
  }
}

function openCancel(button) {
  cancelTarget = myBookings.find(item => item.id === Number(button.dataset.cancel));
  get('cancel-error').replaceChildren();
  get('cancel-summary').textContent = `取消「${cancelTarget.title}」后将释放 ${intervalLabel(cancelTarget)} 时段。`;
  cancelDialog.showModal();
}

async function confirmCancel(event) {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const booking = await api.cancelBooking(cancelTarget.id);
    cancelDialog.close();
    pageStatus(`已取消预约 · ${booking.title}，时段已释放。`);
    await refresh();
  } catch (error) {
    get('cancel-error').textContent = errorLabel(error);
  } finally {
    button.disabled = false;
  }
}

get('venues').addEventListener('click', event => {
  const button = event.target.closest('[data-venue]');
  if (!button) return;
  selectedVenue = Number(button.dataset.venue);
  for (const option of get('venues').querySelectorAll('[data-venue]')) {
    option.setAttribute('aria-pressed', String(option === button));
  }
  loadSchedule();
});
scheduleDate.addEventListener('change', () => {
  if (scheduleDate.value) loadSchedule();
});
get('my-filter').addEventListener('submit', event => {
  event.preventDefault();
  loadMyBookings();
});
get('my-bookings-rows').addEventListener('click', event => {
  const button = event.target.closest('[data-cancel]');
  if (button) openCancel(button);
});
document.querySelectorAll('[data-close]').forEach(button => {
  button.addEventListener('click', () => button.closest('dialog').close());
});
get('new-booking').addEventListener('click', openBooking);
get('confirm-cancel').addEventListener('click', confirmCancel);
bookingForm.addEventListener('submit', saveBooking);

async function initialize() {
  scheduleDate.value = document.body.dataset.today;
  try {
    ({items: venues} = await api.listVenues());
    if (!venues.length) return pageStatus('暂无可预约场地。');
    selectedVenue = venues[0].id;
    for (const venue of venues) bookingForm.elements.venue_id.add(new Option(venue.name, venue.id));
    buttonVenue();
    get('new-booking').disabled = false;
    emit('ready', {venues, refresh, loadMyBookings});
    await refresh();
  } catch (error) {
    pageStatus(errorLabel(error), true);
  }
}

initialize();
