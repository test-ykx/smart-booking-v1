export const localMinute = (date, time) => `${date}T${time}+08:00`;
export const localDate = dateTime => dateTime.slice(0, 10);
export const localTime = dateTime => dateTime.slice(11, 16);
export const intervalLabel = booking => `${localTime(booking.start_at)}–${localTime(booking.end_at)}`;

export function schedulePosition(dateTime) {
  const [hours, minutes] = localTime(dateTime).split(':').map(Number);
  return (hours * 60 + minutes - 8 * 60) / (14 * 60) * 100;
}
