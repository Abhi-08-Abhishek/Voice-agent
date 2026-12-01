"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  Calendar as CalendarIcon,
  Check,
  ChevronLeft,
  ChevronRight,
  Clock,
  ExternalLink,
  Mail,
  Phone,
  PhoneCall,
  RefreshCw,
  Search,
  Trash2,
  User,
  X,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import type { CallAppointment, CallbackSchedule, PaginatedResponse } from "@/lib/types";

type StatusFilter = "all" | "confirmed" | "completed" | "cancelled";

interface CalendarEntry {
  kind: "appointment" | "callback";
  id: string;
  callSessionId: string | null;
  title: string;
  attendeeName: string;
  attendeeEmail: string | null;
  attendeePhone: string | null;
  startIso: string;
  endIso: string | null;
  timezone: string;
  providerLabel: string;
  status: string;
  meetingUrl: string | null;
  notes: string | null;
}

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function toLocalDateKey(date: Date): string {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const d = String(date.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function buildMonthGrid(monthAnchor: Date): {
  days: Date[];
  gridStart: Date;
  gridEnd: Date;
} {
  const year = monthAnchor.getFullYear();
  const month = monthAnchor.getMonth();
  const firstOfMonth = new Date(year, month, 1);
  // Monday = 0 ... Sunday = 6
  const mondayOffset = (firstOfMonth.getDay() + 6) % 7;
  const gridStart = new Date(year, month, 1 - mondayOffset, 0, 0, 0, 0);
  const days: Date[] = [];
  for (let i = 0; i < 42; i++) {
    days.push(new Date(gridStart.getFullYear(), gridStart.getMonth(), gridStart.getDate() + i));
  }
  const lastDay = days[41];
  const gridEnd = new Date(
    lastDay.getFullYear(),
    lastDay.getMonth(),
    lastDay.getDate(),
    23,
    59,
    59,
    999,
  );
  return { days, gridStart, gridEnd };
}

function formatSlotTime(startIso: string, endIso: string | null): string {
  const start = new Date(startIso);
  const startStr = start.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (!endIso) return startStr;
  const end = new Date(endIso);
  const endStr = end.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return `${startStr} – ${endStr}`;
}

function statusBadgeStyle(status: string): string {
  const norm = status.toLowerCase();
  if (norm === "confirmed") return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (norm === "completed") return "border-sky-200 bg-sky-50 text-sky-800";
  if (norm === "cancelled" || norm === "missed") return "border-rose-200 bg-rose-50 text-rose-700";
  return "border-amber-200 bg-amber-50 text-amber-800";
}

function formatProviderName(provider: string): string {
  if (provider === "workspace_crm") return "Workspace CRM";
  if (provider === "google_calendar") return "Google Calendar";
  if (provider === "lead_callback") return "Follow-up Callback";
  return provider.replace(/_/g, " ");
}

export default function CalendarPage() {
  const today = useMemo(() => new Date(), []);
  const todayKey = useMemo(() => toLocalDateKey(today), [today]);

  const [monthAnchor, setMonthAnchor] = useState<Date>(
    () => new Date(today.getFullYear(), today.getMonth(), 1),
  );
  const [selectedDateKey, setSelectedDateKey] = useState<string>(todayKey);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [includeCallbacks, setIncludeCallbacks] = useState<boolean>(false);
  const [searchQuery, setSearchQuery] = useState<string>("");

  const [appointments, setAppointments] = useState<CallAppointment[]>([]);
  const [callbacks, setCallbacks] = useState<CallbackSchedule[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const { days, gridStart, gridEnd } = useMemo(() => buildMonthGrid(monthAnchor), [monthAnchor]);

  const loadSchedule = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({
        start_date: gridStart.toISOString(),
        end_date: gridEnd.toISOString(),
        deduplicate: "true",
        page_size: "100",
      });
      const apptPromise = apiFetch<PaginatedResponse<CallAppointment>>(
        `/calls/appointments?${qs.toString()}`,
      );
      const cbPromise = includeCallbacks
        ? apiFetch<PaginatedResponse<CallbackSchedule>>("/leads/callbacks?page_size=100")
        : Promise.resolve(null);

      const [apptRes, cbRes] = await Promise.all([apptPromise, cbPromise]);
      setAppointments(apptRes.items);
      setCallbacks(cbRes?.items ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load calendar schedule");
    } finally {
      setLoading(false);
    }
  }, [gridStart, gridEnd, includeCallbacks]);

  useEffect(() => {
    void loadSchedule();
  }, [loadSchedule]);

  const normalizedEntries = useMemo<CalendarEntry[]>(() => {
    const mapped: CalendarEntry[] = appointments.map((appt) => ({
      kind: "appointment",
      id: appt.id,
      callSessionId: appt.call_session_id,
      title: appt.meeting_title || "Appointment",
      attendeeName: appt.attendee_name || "Customer",
      attendeeEmail: appt.attendee_email,
      attendeePhone: appt.attendee_phone,
      startIso: appt.scheduled_start,
      endIso: appt.scheduled_end,
      timezone: appt.timezone,
      providerLabel: formatProviderName(appt.calendar_provider),
      status: appt.status,
      meetingUrl: appt.meeting_url,
      notes: appt.notes,
    }));

    if (includeCallbacks) {
      for (const cb of callbacks) {
        const dt = new Date(cb.scheduled_for);
        if (dt < gridStart || dt > gridEnd) continue;
        mapped.push({
          kind: "callback",
          id: cb.id,
          callSessionId: cb.source_call_id,
          title: "Scheduled Callback",
          attendeeName: `Lead ${cb.lead_id.slice(0, 8)}`,
          attendeeEmail: null,
          attendeePhone: null,
          startIso: cb.scheduled_for,
          endIso: null,
          timezone: cb.timezone,
          providerLabel: "Follow-up Callback",
          status: cb.status === "pending" ? "confirmed" : cb.status,
          meetingUrl: null,
          notes: cb.notes,
        });
      }
    }

    const q = searchQuery.trim().toLowerCase();
    return mapped
      .filter((entry) => {
        if (statusFilter !== "all" && entry.status.toLowerCase() !== statusFilter) {
          return false;
        }
        if (!q) return true;
        return (
          entry.title.toLowerCase().includes(q) ||
          entry.attendeeName.toLowerCase().includes(q) ||
          (entry.attendeeEmail?.toLowerCase().includes(q) ?? false) ||
          (entry.attendeePhone?.toLowerCase().includes(q) ?? false) ||
          (entry.notes?.toLowerCase().includes(q) ?? false)
        );
      })
      .sort((a, b) => new Date(a.startIso).getTime() - new Date(b.startIso).getTime());
  }, [appointments, callbacks, includeCallbacks, gridStart, gridEnd, statusFilter, searchQuery]);

  const entriesByDate = useMemo(() => {
    const map = new Map<string, CalendarEntry[]>();
    for (const entry of normalizedEntries) {
      const key = toLocalDateKey(new Date(entry.startIso));
      const existing = map.get(key);
      if (existing) existing.push(entry);
      else map.set(key, [entry]);
    }
    return map;
  }, [normalizedEntries]);

  const selectedEntries = useMemo(
    () => entriesByDate.get(selectedDateKey) ?? [],
    [entriesByDate, selectedDateKey],
  );

  const selectedDateObj = useMemo(() => {
    const [y, m, d] = selectedDateKey.split("-").map(Number);
    return new Date(y, m - 1, d);
  }, [selectedDateKey]);

  const stats = useMemo(() => {
    const monthNum = monthAnchor.getMonth();
    const monthYear = monthAnchor.getFullYear();
    let inMonth = 0;
    let confirmed = 0;
    let completed = 0;
    for (const e of normalizedEntries) {
      const dt = new Date(e.startIso);
      if (dt.getMonth() === monthNum && dt.getFullYear() === monthYear) {
        inMonth++;
      }
      if (e.status.toLowerCase() === "confirmed") confirmed++;
      if (e.status.toLowerCase() === "completed") completed++;
    }
    return {
      inMonth,
      todayCount: entriesByDate.get(todayKey)?.length ?? 0,
      confirmed,
      completed,
    };
  }, [normalizedEntries, monthAnchor, entriesByDate, todayKey]);

  function stepMonth(delta: number) {
    setMonthAnchor((prev) => new Date(prev.getFullYear(), prev.getMonth() + delta, 1));
  }

  function jumpToday() {
    setMonthAnchor(new Date(today.getFullYear(), today.getMonth(), 1));
    setSelectedDateKey(todayKey);
  }

  async function handleStatusChange(entry: CalendarEntry, nextStatus: "completed" | "cancelled") {
    setBusyId(entry.id);
    setError(null);
    try {
      if (entry.kind === "appointment") {
        await apiFetch(`/calls/appointments/${entry.id}`, {
          method: "PATCH",
          body: JSON.stringify({ status: nextStatus }),
        });
      } else {
        await apiFetch(`/leads/callbacks/${entry.id}`, {
          method: "PATCH",
          body: JSON.stringify({ status: nextStatus }),
        });
      }
      await loadSchedule();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update status");
    } finally {
      setBusyId(null);
    }
  }

  async function handleDeleteAppointment(entry: CalendarEntry) {
    if (entry.kind !== "appointment") return;
    setBusyId(entry.id);
    setError(null);
    try {
      await apiFetch(`/calls/appointments/${entry.id}`, { method: "DELETE" });
      await loadSchedule();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete appointment");
    } finally {
      setBusyId(null);
    }
  }

  const monthHeading = monthAnchor.toLocaleDateString("en-US", {
    month: "long",
    year: "numeric",
  });

  return (
    <AppShell
      title="Appointment Calendar"
      subtitle="Date-wise schedule of bookings captured during live AI voice and chat conversations"
      actions={
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={jumpToday}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#e5e7eb] bg-white px-3 py-1.5 text-[12px] font-medium text-slate-800 hover:bg-slate-50 shadow-2xs transition cursor-pointer focus-visible:outline-2 focus-visible:outline-sky-600 focus-visible:outline-offset-2 motion-reduce:transition-none"
          >
            Today
          </button>
          <button
            type="button"
            onClick={() => void loadSchedule()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#e5e7eb] bg-white px-3 py-1.5 text-[12px] font-medium text-slate-800 hover:bg-slate-50 shadow-2xs transition cursor-pointer disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-sky-600 focus-visible:outline-offset-2 motion-reduce:transition-none"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      }
    >
      <div className="space-y-4">
        {error && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-[12.5px] text-rose-700">
            {error}
          </div>
        )}

        {/* Architectural Metric Strip (Clean Dividers, Zero Clutter) */}
        <div className="grid grid-cols-2 divide-y sm:grid-cols-4 sm:divide-y-0 sm:divide-x divide-[#e5e7eb] rounded-xl border border-[#e5e7eb] bg-[#fbfbfc]">
          <div className="px-4 py-3">
            <p className="text-[11px] font-medium uppercase tracking-wider text-slate-500">
              In {monthAnchor.toLocaleDateString("en-US", { month: "short" })}
            </p>
            <p className="mt-0.5 text-lg font-semibold text-slate-900 tabular-nums">
              {stats.inMonth}
            </p>
          </div>
          <div className="px-4 py-3">
            <p className="text-[11px] font-medium uppercase tracking-wider text-slate-500">Today</p>
            <p className="mt-0.5 text-lg font-semibold text-sky-700 tabular-nums">
              {stats.todayCount}
            </p>
          </div>
          <div className="px-4 py-3">
            <p className="text-[11px] font-medium uppercase tracking-wider text-slate-500">
              Confirmed
            </p>
            <p className="mt-0.5 text-lg font-semibold text-emerald-700 tabular-nums">
              {stats.confirmed}
            </p>
          </div>
          <div className="px-4 py-3">
            <p className="text-[11px] font-medium uppercase tracking-wider text-slate-500">
              Completed
            </p>
            <p className="mt-0.5 text-lg font-semibold text-slate-900 tabular-nums">
              {stats.completed}
            </p>
          </div>
        </div>

        {/* Filter & Month Control Strip */}
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#e5e7eb] bg-white px-4 py-3">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => stepMonth(-1)}
              aria-label="Previous month"
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-[#e5e7eb] text-slate-700 hover:bg-slate-50 cursor-pointer focus-visible:outline-2 focus-visible:outline-sky-600 focus-visible:outline-offset-2"
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
            <h2 className="min-w-[145px] text-center text-[14px] font-semibold text-slate-900">
              {monthHeading}
            </h2>
            <button
              type="button"
              onClick={() => stepMonth(1)}
              aria-label="Next month"
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-[#e5e7eb] text-slate-700 hover:bg-slate-50 cursor-pointer focus-visible:outline-2 focus-visible:outline-sky-600 focus-visible:outline-offset-2"
            >
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-lg border border-[#e5e7eb] bg-[#fbfbfc] p-0.5 text-[11.5px]">
              {(["all", "confirmed", "completed", "cancelled"] as StatusFilter[]).map((st) => (
                <button
                  key={st}
                  type="button"
                  onClick={() => setStatusFilter(st)}
                  className={`rounded-md px-2.5 py-1 font-medium capitalize transition cursor-pointer motion-reduce:transition-none ${
                    statusFilter === st
                      ? "bg-white text-slate-900 shadow-2xs"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  {st}
                </button>
              ))}
            </div>

            <button
              type="button"
              onClick={() => setIncludeCallbacks((prev) => !prev)}
              aria-pressed={includeCallbacks}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11.5px] font-medium transition cursor-pointer motion-reduce:transition-none ${
                includeCallbacks
                  ? "border-amber-300 bg-amber-50 text-amber-800"
                  : "border-[#e5e7eb] bg-white text-slate-600 hover:bg-slate-50"
              }`}
            >
              <PhoneCall className="h-3.5 w-3.5" />
              <span>Lead Callbacks</span>
            </button>

            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <input
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Filter attendee or title..."
                aria-label="Filter appointments"
                className="w-48 rounded-lg border border-[#e5e7eb] bg-white py-1.5 pl-8 pr-2.5 text-[12px] text-slate-800 placeholder:text-slate-400 focus:border-sky-600 focus:outline-none"
              />
            </div>
          </div>
        </div>

        {/* Main Split View: 7-Column Calendar Matrix + Selected Date Agenda */}
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* Calendar Matrix */}
          <div className="lg:col-span-8 overflow-hidden rounded-xl border border-[#e5e7eb] bg-white">
            <div className="grid grid-cols-7 border-b border-[#e5e7eb] bg-[#fbfbfc]">
              {WEEKDAYS.map((day) => (
                <div
                  key={day}
                  className="px-2 py-2.5 text-center text-[11px] font-semibold uppercase tracking-wider text-slate-500"
                >
                  {day}
                </div>
              ))}
            </div>

            {loading && appointments.length === 0 ? (
              <div className="grid grid-cols-7 divide-x divide-y divide-[#e5e7eb]">
                {Array.from({ length: 35 }).map((_, idx) => (
                  <div key={idx} className="h-24 bg-slate-50/50 p-2 animate-pulse" />
                ))}
              </div>
            ) : (
              <div className="grid grid-cols-7 border-collapse">
                {days.map((dayDate) => {
                  const key = toLocalDateKey(dayDate);
                  const inCurrentMonth = dayDate.getMonth() === monthAnchor.getMonth();
                  const isToday = key === todayKey;
                  const isSelected = key === selectedDateKey;
                  const dayEvents = entriesByDate.get(key) ?? [];

                  return (
                    <button
                      key={key}
                      type="button"
                      onClick={() => setSelectedDateKey(key)}
                      aria-pressed={isSelected}
                      aria-label={`${dayDate.toLocaleDateString("en-US", {
                        weekday: "short",
                        month: "short",
                        day: "numeric",
                      })}, ${dayEvents.length} scheduled`}
                      className={`group flex min-h-[76px] sm:min-h-[98px] flex-col items-stretch border-b border-r border-[#e5e7eb] p-1.5 sm:p-2 text-left transition cursor-pointer focus-visible:z-10 focus-visible:outline-2 focus-visible:outline-sky-600 focus-visible:-outline-offset-2 motion-reduce:transition-none ${
                        isSelected
                          ? "bg-sky-50/70 ring-1 ring-inset ring-sky-600"
                          : inCurrentMonth
                            ? "bg-white hover:bg-slate-50/80"
                            : "bg-[#fbfbfc] text-slate-400 hover:bg-slate-50"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1">
                        <span
                          className={`inline-flex h-6 w-6 items-center justify-center rounded-full text-[11.5px] font-semibold tabular-nums ${
                            isToday
                              ? "bg-slate-900 text-white"
                              : isSelected
                                ? "text-sky-800"
                                : inCurrentMonth
                                  ? "text-slate-800"
                                  : "text-slate-400"
                          }`}
                        >
                          {dayDate.getDate()}
                        </span>

                        {dayEvents.length > 0 && (
                          <span className="rounded-full bg-emerald-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-emerald-800 tabular-nums">
                            {dayEvents.length}
                          </span>
                        )}
                      </div>

                      {/* Event Chips (Desktop) */}
                      <div className="mt-1.5 hidden space-y-1 sm:block">
                        {dayEvents.slice(0, 2).map((evt) => (
                          <div
                            key={`${evt.kind}-${evt.id}`}
                            className={`truncate rounded px-1.5 py-0.5 text-[10.5px] font-medium leading-tight ${
                              evt.kind === "callback"
                                ? "border border-amber-200 bg-amber-50 text-amber-800"
                                : evt.status.toLowerCase() === "cancelled"
                                  ? "border border-rose-200 bg-rose-50/70 text-rose-700 line-through"
                                  : "border border-emerald-200 bg-emerald-50 text-emerald-900"
                            }`}
                          >
                            <span className="font-mono text-[9.5px] opacity-80">
                              {new Date(evt.startIso).toLocaleTimeString([], {
                                hour: "numeric",
                                minute: "2-digit",
                              })}
                            </span>{" "}
                            <span>{evt.attendeeName}</span>
                          </div>
                        ))}
                        {dayEvents.length > 2 && (
                          <p className="px-1 text-[10px] font-medium text-slate-500">
                            +{dayEvents.length - 2} more
                          </p>
                        )}
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          {/* Right Panel: Selected Date Agenda */}
          <aside className="lg:col-span-4 flex flex-col rounded-xl border border-[#e5e7eb] bg-white">
            <div className="flex items-center justify-between gap-2 border-b border-[#e5e7eb] bg-[#fbfbfc] px-4 py-3">
              <div className="min-w-0">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  Selected Date
                </p>
                <h3 className="truncate text-[14px] font-semibold text-slate-900">
                  {selectedDateObj.toLocaleDateString("en-US", {
                    weekday: "short",
                    month: "short",
                    day: "numeric",
                    year: "numeric",
                  })}
                </h3>
              </div>
              <span className="shrink-0 rounded-full border border-[#e5e7eb] bg-white px-2.5 py-0.5 font-mono text-[11px] font-medium text-slate-700">
                {selectedEntries.length} {selectedEntries.length === 1 ? "item" : "items"}
              </span>
            </div>

            <div className="flex-1 divide-y divide-[#e5e7eb] overflow-y-auto overscroll-contain max-h-[600px]">
              {selectedEntries.length === 0 ? (
                <div className="flex flex-col items-center justify-center px-5 py-14 text-center">
                  <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-full border border-[#e5e7eb] bg-[#fbfbfc] text-slate-400">
                    <CalendarIcon className="h-5 w-5" />
                  </div>
                  <p className="text-[13px] font-medium text-slate-800">
                    No appointments on this date
                  </p>
                  <p className="mt-1 max-w-xs text-[11.5px] text-slate-500">
                    Select another highlighted day on the calendar or test a booking in AI Agents.
                  </p>
                </div>
              ) : (
                selectedEntries.map((entry) => {
                  const isBusy = busyId === entry.id;
                  const statusLower = entry.status.toLowerCase();
                  return (
                    <div key={`${entry.kind}-${entry.id}`} className="p-4 space-y-2.5">
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <h4 className="truncate text-[13px] font-semibold text-slate-900">
                            {entry.title}
                          </h4>
                          <p className="mt-0.5 inline-flex items-center gap-1.5 text-[11.5px] font-medium text-sky-700">
                            <Clock className="h-3.5 w-3.5 shrink-0" />
                            <span>{formatSlotTime(entry.startIso, entry.endIso)}</span>
                            <span className="text-[10.5px] font-normal text-slate-400">
                              ({entry.timezone})
                            </span>
                          </p>
                        </div>
                        <span
                          className={`shrink-0 rounded-md border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${statusBadgeStyle(
                            entry.status,
                          )}`}
                        >
                          {entry.status}
                        </span>
                      </div>

                      <div className="space-y-1 text-[12px] text-slate-600">
                        <p className="flex items-center gap-1.5 text-slate-800 font-medium">
                          <User className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                          <span className="truncate">{entry.attendeeName}</span>
                        </p>
                        {entry.attendeeEmail && (
                          <p className="flex items-center gap-1.5 truncate">
                            <Mail className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                            <a
                              href={`mailto:${entry.attendeeEmail}`}
                              className="truncate hover:text-sky-700 hover:underline"
                            >
                              {entry.attendeeEmail}
                            </a>
                          </p>
                        )}
                        {entry.attendeePhone && (
                          <p className="flex items-center gap-1.5 font-mono text-[11.5px]">
                            <Phone className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                            <span>{entry.attendeePhone}</span>
                          </p>
                        )}
                      </div>

                      {entry.notes && (
                        <p className="rounded-lg border border-[#e5e7eb] bg-[#fbfbfc] px-2.5 py-2 text-[11.5px] text-slate-600 leading-relaxed">
                          {entry.notes}
                        </p>
                      )}

                      <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                        <span className="rounded bg-slate-100 px-2 py-0.5 text-[10.5px] font-medium text-slate-600">
                          {entry.providerLabel}
                        </span>

                        <div className="flex flex-wrap items-center gap-1.5">
                          {entry.meetingUrl && (
                            <a
                              href={entry.meetingUrl}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2 py-1 text-[11px] font-medium text-emerald-800 hover:bg-emerald-100"
                            >
                              Meet <ExternalLink className="h-3 w-3" />
                            </a>
                          )}

                          {entry.callSessionId && (
                            <Link
                              href={`/calls/${entry.callSessionId}`}
                              className="inline-flex items-center gap-1 rounded-md border border-[#e5e7eb] bg-white px-2 py-1 text-[11px] font-medium text-slate-800 hover:bg-slate-50"
                            >
                              View Call
                            </Link>
                          )}

                          {statusLower === "confirmed" && (
                            <>
                              <button
                                type="button"
                                disabled={isBusy}
                                onClick={() => void handleStatusChange(entry, "completed")}
                                title="Mark completed"
                                aria-label="Mark completed"
                                className="inline-flex items-center gap-1 rounded-md border border-[#e5e7eb] bg-white px-2 py-1 text-[11px] font-medium text-emerald-700 hover:bg-emerald-50 disabled:opacity-50 cursor-pointer"
                              >
                                <Check className="h-3 w-3" />
                                Done
                              </button>
                              <button
                                type="button"
                                disabled={isBusy}
                                onClick={() => void handleStatusChange(entry, "cancelled")}
                                title="Cancel appointment"
                                aria-label="Cancel appointment"
                                className="inline-flex items-center gap-1 rounded-md border border-[#e5e7eb] bg-white px-2 py-1 text-[11px] font-medium text-amber-700 hover:bg-amber-50 disabled:opacity-50 cursor-pointer"
                              >
                                <X className="h-3 w-3" />
                              </button>
                            </>
                          )}

                          {entry.kind === "appointment" && (
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => void handleDeleteAppointment(entry)}
                              title="Delete appointment"
                              aria-label="Delete appointment"
                              className="inline-flex items-center rounded-md border border-[#e5e7eb] bg-white p-1 text-slate-400 hover:border-rose-200 hover:bg-rose-50 hover:text-rose-700 disabled:opacity-50 cursor-pointer"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </aside>
        </div>
      </div>
    </AppShell>
  );
}
