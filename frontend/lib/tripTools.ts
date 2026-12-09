import type { ItineraryDay } from "./types";

export function formatHour(hour: number) {
  const minutes = Math.round(hour * 60);
  const hours = Math.floor(minutes / 60) % 24;
  const clock = `${hours % 12 || 12}:${String(minutes % 60).padStart(2, "0")} ${hours >= 12 ? "PM" : "AM"}`;
  return minutes === 1440 ? `${clock} (+1 day)` : clock;
}

export function mapsLink(name: string, destination: string, directions = false) {
  const target = [name, destination].filter(Boolean).join(", ");
  const url = new URL(directions ? "https://www.google.com/maps/dir/" : "https://www.google.com/maps/search/");
  url.searchParams.set("api", "1");
  url.searchParams.set(directions ? "destination" : "query", target);
  return url.href;
}

export function localClock(date: Date, timeZone: string) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone, year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(date);
  const part = (name: Intl.DateTimeFormatPartTypes) => parts.find((value) => value.type === name)!.value;
  return { date: `${part("year")}-${part("month")}-${part("day")}`, hour: +part("hour") + +part("minute") / 60 };
}

function calendarTime(day: string, hour: number, zone: string) {
  const utc = Date.parse(`${day}T00:00:00Z`) + Math.round(hour * 60) * 60_000;
  let candidate = utc;
  for (let attempt = 0; attempt < 4; attempt += 1) {
    const local = localClock(new Date(candidate), zone);
    const viewed = Date.parse(`${local.date}T00:00:00Z`) + Math.round(local.hour * 60) * 60_000;
    if (viewed === utc) return stamp(new Date(candidate));
    candidate += utc - viewed;
  }
  throw new Error(`A time on ${day} does not exist in ${zone}. Check the trip’s time zone.`);
}

const stamp = (value: Date) => value.toISOString().replace(/[-:]|\.\d{3}/g, "");
const escape = (value: string) => value.replace(/\\/g, "\\\\").replace(/\r?\n|\r/g, "\\n").replace(/([;,])/g, "\\$1");

function fold(line: string) {
  const encoder = new TextEncoder();
  let folded = "";
  let length = 0;
  for (const character of line) {
    const size = encoder.encode(character).length;
    if (length + size > 75) {
      folded += "\r\n ";
      length = 1;
    }
    folded += character;
    length += size;
  }
  return folded;
}

export function exportCalendar(days: ItineraryDay[], tripId: string, zones: Record<string, string>) {
  const now = stamp(new Date());
  const events = days.flatMap((day) => day.date ? day.items.map((item) => {
    const zone = zones[day.destination];
    return [
      "BEGIN:VEVENT",
      `UID:${tripId}-${item.kind === "meal" ? `${day.day_number}-` : ""}${encodeURIComponent(item.activity_id)}@odyssey`,
      `DTSTAMP:${now}`,
      `DTSTART:${calendarTime(day.date!, item.start_hour, zone)}`,
      `DTEND:${calendarTime(day.date!, item.end_hour, zone)}`,
      `SUMMARY:${escape(item.activity_name)}`,
      `LOCATION:${escape(day.destination)}`,
      `DESCRIPTION:${escape(`Planned time in ${zone}. Verify details before travelling.`)}`,
      "END:VEVENT",
    ];
  }) : []);
  const body = [
    "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Odyssey//Itinerary//EN", "CALSCALE:GREGORIAN",
    ...events.flat(), "END:VCALENDAR",
  ].map(fold).join("\r\n") + "\r\n";
  const url = URL.createObjectURL(new Blob([body], { type: "text/calendar;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "odyssey-itinerary.ics";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
