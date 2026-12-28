export const DEFAULT_TIMEZONE = 'America/Sao_Paulo';

export const COMMON_TIMEZONES: { value: string; label: string }[] = [
  { value: 'America/Sao_Paulo', label: 'America/Sao_Paulo — Brasília / São Paulo (BRT)' },
  { value: 'America/Fortaleza', label: 'America/Fortaleza — Nordeste (BRT)' },
  { value: 'America/Belem', label: 'America/Belem — Belém (BRT)' },
  { value: 'America/Manaus', label: 'America/Manaus — Manaus (AMT)' },
  { value: 'America/Cuiaba', label: 'America/Cuiaba — Cuiabá (AMT)' },
  { value: 'America/Rio_Branco', label: 'America/Rio_Branco — Rio Branco (ACT)' },
  { value: 'America/Noronha', label: 'America/Noronha — Fernando de Noronha (FNT)' },
  { value: 'UTC', label: 'UTC — Tempo Universal Coordenado' },
  { value: 'America/Argentina/Buenos_Aires', label: 'America/Argentina/Buenos_Aires (ART)' },
  { value: 'America/New_York', label: 'America/New_York — Nova York (EST/EDT)' },
  { value: 'America/Los_Angeles', label: 'America/Los_Angeles — Los Angeles (PST/PDT)' },
  { value: 'Europe/Lisbon', label: 'Europe/Lisbon — Lisboa (WET/WEST)' },
  { value: 'Europe/London', label: 'Europe/London — Londres (GMT/BST)' },
  { value: 'Europe/Madrid', label: 'Europe/Madrid — Madri / Europa Central (CET)' },
  { value: 'Asia/Tokyo', label: 'Asia/Tokyo — Tóquio (JST)' },
];

export function getBrowserTimeZone(): string {
  try {
    const detected = Intl.DateTimeFormat().resolvedOptions().timeZone;
    return detected || DEFAULT_TIMEZONE;
  } catch {
    return DEFAULT_TIMEZONE;
  }
}

export function safeTimeZone(tz?: string | null): string {
  const candidate = (tz || '').trim() || DEFAULT_TIMEZONE;
  try {
    new Intl.DateTimeFormat('pt-BR', { timeZone: candidate });
    return candidate;
  } catch {
    return DEFAULT_TIMEZONE;
  }
}

export function formatDateInTimeZone(
  iso: string | null | undefined,
  timeZone?: string | null
): string {
  if (!iso) return '—';
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return '—';
  return dt.toLocaleString('pt-BR', {
    timeZone: safeTimeZone(timeZone),
    day: '2-digit',
    month: '2-digit',
    year: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function formatCurrentClockInTimeZone(timeZone?: string | null): string {
  const tz = safeTimeZone(timeZone);
  return new Date().toLocaleString('pt-BR', {
    timeZone: tz,
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    timeZoneName: 'short',
  });
}

export function getTimeZoneOffsetLabel(timeZone?: string | null): string {
  const tz = safeTimeZone(timeZone);
  try {
    const parts = new Intl.DateTimeFormat('pt-BR', {
      timeZone: tz,
      timeZoneName: 'shortOffset',
    }).formatToParts(new Date());
    const offset = parts.find((p) => p.type === 'timeZoneName')?.value;
    return offset ? `${tz} (${offset})` : tz;
  } catch {
    return tz;
  }
}

function formatHmInTimeZone(date: Date, timeZone: string): string {
  return new Intl.DateTimeFormat('pt-BR', {
    timeZone,
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(date);
}

const WEEKDAY_PLURAL: Record<string, string> = {
  domingo: 'Domingos',
  'segunda-feira': 'Segundas',
  'terça-feira': 'Terças',
  'quarta-feira': 'Quartas',
  'quinta-feira': 'Quintas',
  'sexta-feira': 'Sextas',
  sábado: 'Sábados',
};

/**
 * Translates a 5-field UTC cron expression into its human-readable equivalent
 * in the user's preferred IANA timezone.
 */
export function describeUtcCronInTimeZone(
  cronExpr: string,
  timeZone?: string | null
): string | null {
  const tz = safeTimeZone(timeZone);
  const parts = cronExpr.trim().split(/\s+/);
  if (parts.length !== 5) return null;

  const [minPart, hrPart, domPart, monPart, dowPart] = parts;
  if (monPart !== '*') return null;

  const isInt = (s: string) => /^\d+$/.test(s);
  const now = new Date();
  const refYear = now.getUTCFullYear();
  const refMonth = now.getUTCMonth();
  const refDay = now.getUTCDate();

  // Case 1: Every hour (e.g. "0 * * * *")
  if (isInt(minPart) && hrPart === '*' && domPart === '*' && dowPart === '*') {
    const minute = Number(minPart);
    if (minute < 0 || minute > 59) return null;
    const sample = new Date(Date.UTC(refYear, refMonth, refDay, 0, minute));
    const localMin = formatHmInTimeZone(sample, tz).split(':')[1] ?? String(minute).padStart(2, '0');
    return `A cada hora, no minuto :${localMin} (${tz})`;
  }

  // Case 2: Every N hours (e.g. "0 */6 * * *")
  if (isInt(minPart) && /^\*\/\d+$/.test(hrPart) && domPart === '*' && dowPart === '*') {
    const minute = Number(minPart);
    const step = Number(hrPart.slice(2));
    if (minute < 0 || minute > 59 || step <= 0 || step > 24) return null;
    const times: string[] = [];
    for (let h = 0; h < 24; h += step) {
      const sample = new Date(Date.UTC(refYear, refMonth, refDay, h, minute));
      times.push(formatHmInTimeZone(sample, tz));
    }
    const uniqueSorted = Array.from(new Set(times)).sort();
    const preview =
      uniqueSorted.length <= 6
        ? uniqueSorted.join(', ')
        : `${uniqueSorted.slice(0, 4).join(', ')}...`;
    return `A cada ${step}h em ${tz}: ${preview}`;
  }

  // Remaining cases require fixed hour & minute
  if (!isInt(minPart) || !isInt(hrPart)) return null;
  const minute = Number(minPart);
  const hour = Number(hrPart);
  if (minute < 0 || minute > 59 || hour < 0 || hour > 23) return null;

  // Case 3: Daily (e.g. "0 3 * * *")
  if (domPart === '*' && dowPart === '*') {
    const sample = new Date(Date.UTC(refYear, refMonth, refDay, hour, minute));
    const hm = formatHmInTimeZone(sample, tz);
    return `Todos os dias às ${hm} em ${tz}`;
  }

  // Case 4: Weekly (e.g. "0 3 * * 0")
  if (domPart === '*' && /^[0-7]$/.test(dowPart)) {
    const dow = Number(dowPart) % 7; // 0 = Sunday
    // 2026-01-04 is a Sunday in UTC
    const sample = new Date(Date.UTC(2026, 0, 4 + dow, hour, minute));
    const hm = formatHmInTimeZone(sample, tz);
    const wdRaw = new Intl.DateTimeFormat('pt-BR', {
      timeZone: tz,
      weekday: 'long',
    })
      .format(sample)
      .toLowerCase();
    const wdLabel = WEEKDAY_PLURAL[wdRaw] || wdRaw;
    return `${wdLabel} às ${hm} em ${tz}`;
  }

  // Case 5: Specific day(s) of month (e.g. "0 3 1 * *" or "0 3 1,15 * *")
  if (dowPart === '*' && /^\d+(,\d+)*$/.test(domPart)) {
    const sample = new Date(Date.UTC(refYear, refMonth, 15, hour, minute));
    const hm = formatHmInTimeZone(sample, tz);
    const localDay = Number(
      new Intl.DateTimeFormat('en-US', { timeZone: tz, day: 'numeric' }).format(sample)
    );
    const dayShift = localDay - 15;
    const shiftHint =
      dayShift < 0
        ? ' (véspera no seu fuso)'
        : dayShift > 0
          ? ' (dia seguinte no seu fuso)'
          : '';
    return `Dia(s) ${domPart} UTC → às ${hm} em ${tz}${shiftHint}`;
  }

  return null;
}
