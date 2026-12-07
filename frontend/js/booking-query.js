import {intervalLabel} from './time.js';

const suggestionsBox = document.getElementById('booking-suggestions');
const bookingForm = document.getElementById('booking-form');
const filterBox = document.getElementById('booking-filters');
const organizerForm = document.getElementById('my-filter');
const intervalFields = ['venue_id', 'date', 'start', 'end'];
let submittedInterval;

suggestionsBox.setAttribute('aria-live', 'polite');

function intervalKey() {
  return intervalFields.map(name => bookingForm.elements[name].value).join('|');
}

function clearSuggestions() {
  suggestionsBox.replaceChildren();
}

document.addEventListener('booking:editor-open', clearSuggestions);
document.addEventListener('booking:before-submit', () => {
  submittedInterval = intervalKey();
  clearSuggestions();
});
bookingForm.addEventListener('input', event => {
  if (intervalFields.includes(event.target.name)) clearSuggestions();
});

document.addEventListener('booking:error', ({detail: {error, useSuggestion}}) => {
  const candidates = error.details?.suggestions;
  if (error.code !== 'TIME_CONFLICT' || !Array.isArray(candidates) || submittedInterval !== intervalKey()) return;

  const heading = document.createElement('p');
  heading.textContent = candidates.length ? '改期建议' : '当天没有可容纳此预约时长的空闲时段。';
  suggestionsBox.replaceChildren(heading);
  if (!candidates.length) return;

  const actions = document.createElement('div');
  actions.className = 'suggestion-actions';
  for (const candidate of candidates) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = `采纳 ${intervalLabel(candidate)}`;
    button.addEventListener('click', () => useSuggestion(candidate));
    actions.append(button);
  }
  suggestionsBox.append(actions);
});

document.addEventListener('booking:ready', ({detail: {venues, loadMyBookings}}) => {
  filterBox.innerHTML = `
    <form class="booking-query-filters" aria-label="预约筛选">
      <label>筛选场地<select name="venue_id"><option value="">全部场地</option></select></label>
      <label>筛选日期<input name="date" type="date"></label>
      <label>状态<select name="status">
        <option value="">全部状态</option><option value="active">有效</option>
        <option value="cancelled">已取消</option><option value="preempted">已抢占</option>
      </select></label>
      <label>优先级<select name="priority">
        <option value="">全部优先级</option><option value="normal">普通</option><option value="urgent">高优</option>
      </select></label>
      <button type="button">清除筛选</button>
    </form>`;
  const filters = filterBox.querySelector('form');
  for (const venue of venues) filters.elements.venue_id.add(new Option(venue.name, venue.id));

  document.addEventListener('booking:query', ({detail: query}) => {
    Object.assign(query, Object.fromEntries(new FormData(filters)));
  });
  filters.addEventListener('change', loadMyBookings);
  filters.addEventListener('submit', event => {
    event.preventDefault();
    loadMyBookings();
  });
  filters.querySelector('button').addEventListener('click', () => {
    filters.reset();
    organizerForm.reset();
    loadMyBookings();
  });
});
