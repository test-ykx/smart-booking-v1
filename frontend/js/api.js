export class ApiError extends Error {
  constructor(status, error) {
    super(error?.message || '请求失败，请稍后再试。');
    this.status = status;
    this.code = error?.code || 'REQUEST_FAILED';
    this.details = error?.details || {};
  }
}

async function request(path, {query, body} = {}) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query || {})) {
    if (value !== '' && value != null) params.set(key, value);
  }
  const suffix = params.size ? `?${params}` : '';
  const options = body === undefined ? {} : {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body),
  };
  const response = await fetch(`${path}${suffix}`, options);
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) throw new ApiError(response.status, data?.error);
  return data;
}

export const listVenues = () => request('/api/venues');
export const listBookings = query => request('/api/bookings', {query});
export const createBooking = body => request('/api/bookings', {body});
export const cancelBooking = id => request(`/api/bookings/${encodeURIComponent(id)}/cancel`, {body: {}});
export const getFlags = () => request('/api/feature-flags');
export const setFlags = body => request('/api/feature-flags', {body});
