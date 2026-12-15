export const ELGIN_SHIFTS = { shift1: '07:00-15:20', shift2: '15:20-23:27', shift3: '23:27-07:00' }

export function determineElginShift(now = new Date()) {
  const parts = new Intl.DateTimeFormat('en-GB', {timeZone: 'America/Manaus', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'}).formatToParts(now)
  const minute = Number(parts.find(p => p.type === 'hour').value) * 60 + Number(parts.find(p => p.type === 'minute').value)
  return minute >= 420 && minute < 920 ? '1' : minute >= 920 && minute < 1407 ? '2' : '3'
}
