const whole = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });
const precise = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 2 });
const compact = new Intl.NumberFormat("ko-KR", { notation: "compact", maximumFractionDigits: 1 });

export const units = (value: number) => `${whole.format(value)}개`;
export const count = (value: number) => whole.format(value);
/** 예측값용. 서버가 소수 둘째 자리까지 저장하므로 줄이지 않고 보여준다. */
export const decimal = (value: number) => precise.format(value).replace("-", "−");
export const gbp = (value: number) => `£${whole.format(value)}`;
/** 축 눈금용: 12000 → 1.2만 */
export const short = (value: number) => (Math.abs(value) < 10_000 ? whole.format(value) : compact.format(value));

/** 부호를 붙인 수. 0에는 붙이지 않는다. */
export const signed = (value: number) => `${value > 0 ? "+" : value < 0 ? "−" : ""}${whole.format(Math.abs(value))}`;

/** 지난주 판매량이 0이면 증감률이 없다. */
export function percent(value: number | null): string {
  if (value === null) return "계산 불가";
  return `${value > 0 ? "+" : value < 0 ? "−" : ""}${Math.abs(value).toFixed(1)}%`;
}

const clock = new Intl.DateTimeFormat("ko-KR", { dateStyle: "short", timeStyle: "short", hourCycle: "h23" });
export const moment = (iso: string) => clock.format(new Date(iso));

/** 두 시각 사이의 시간. 95초 → 1분 35초 */
export function elapsed(start: string, end: string): string {
  const seconds = Math.round((Date.parse(end) - Date.parse(start)) / 1000);
  return seconds < 60 ? `${seconds}초` : `${Math.floor(seconds / 60)}분 ${seconds % 60}초`;
}

/** 주 시작일에서 며칠이나 몇 주 떨어진 날. 시간대의 영향을 받지 않게 UTC로만 계산한다. */
export function addDays(day: string, days: number): string {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

export function weeksBetween(start: string, end: string): string[] {
  const weeks = [];
  for (let week = start; week <= end; week = addDays(week, 7)) weeks.push(week);
  return weeks;
}
