"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Brain,
  CalendarClock,
  CheckCircle2,
  Plus,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  Upload,
  Users,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { LeadMemoryCard } from "@/components/LeadMemoryCard";
import { apiFetch } from "@/lib/api";
import type {
  Agent,
  CallbackSchedule,
  ComplianceCheckResult,
  Lead,
  LeadErasureResult,
  LeadImportResult,
  PaginatedResponse,
  RetentionSweepResult,
  SuppressionEntry,
} from "@/lib/types";

export default function LeadsAndCompliancePage() {
  const [leads, setLeads] = useState<Lead[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [agentsMap, setAgentsMap] = useState<Record<string, string>>({});
  const [agentFilter, setAgentFilter] = useState("");
  const [assignedAgentId, setAssignedAgentId] = useState("");
  const [suppressions, setSuppressions] = useState<SuppressionEntry[]>([]);
  const [callbacks, setCallbacks] = useState<CallbackSchedule[]>([]);
  const [search, setSearch] = useState("");
  const [memoryLead, setMemoryLead] = useState<Lead | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Create lead form
  const [fullName, setFullName] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [company, setCompany] = useState("");
  const [preferredLanguage, setPreferredLanguage] = useState("hinglish");
  const [timezone, setTimezone] = useState("Asia/Kolkata");
  const [grantConsent, setGrantConsent] = useState(true);
  const [consentSource, setConsentSource] = useState("web_form_opt_in");
  const [creatingLead, setCreatingLead] = useState(false);

  // CSV Import form
  const [csvFile, setCsvFile] = useState<File | null>(null);
  const [csvGrantConsent, setCsvGrantConsent] = useState(false);
  const [csvConsentSource, setCsvConsentSource] = useState("csv_bulk_upload");
  const [csvSkipDuplicates, setCsvSkipDuplicates] = useState(true);
  const [importingCsv, setImportingCsv] = useState(false);
  const [importResult, setImportResult] = useState<LeadImportResult | null>(null);

  // Callback scheduling form
  const [cbLeadId, setCbLeadId] = useState("");
  const [cbScheduledFor, setCbScheduledFor] = useState("");
  const [cbNotes, setCbNotes] = useState("");
  const [schedulingCallback, setSchedulingCallback] = useState(false);

  // Manual DND suppression form
  const [supPhone, setSupPhone] = useState("");
  const [supReason, setSupReason] = useState<
    "manual" | "trai_dnd" | "user_voice_opt_out" | "dtmf_opt_out"
  >("manual");

  // Compliance gate tester
  const [checkPhone, setCheckPhone] = useState("");
  const [checkType, setCheckType] = useState<
    "promotional_140" | "transactional_160" | "internal_test"
  >("promotional_140");
  const [checkResult, setCheckResult] = useState<ComplianceCheckResult | null>(null);

  const loadData = useCallback(
    async (searchQuery: string = search, agentId: string = agentFilter) => {
      setLoading(true);
      setError(null);
      try {
        const qs = new URLSearchParams({ page_size: "50" });
        if (searchQuery.trim()) qs.set("search", searchQuery.trim());
        if (agentId) qs.set("agent_id", agentId);
        const [leadRes, supRes, cbRes, agentsRes] = await Promise.all([
          apiFetch<PaginatedResponse<Lead>>(`/leads?${qs.toString()}`),
          apiFetch<PaginatedResponse<SuppressionEntry>>("/leads/compliance/suppressions?page_size=50"),
          apiFetch<PaginatedResponse<CallbackSchedule>>("/leads/callbacks?page_size=50"),
          apiFetch<PaginatedResponse<Agent>>("/agents?page_size=100"),
        ]);
        setLeads(leadRes.items);
        setSuppressions(supRes.items);
        setCallbacks(cbRes.items);
        setAgents(agentsRes.items);
        const map: Record<string, string> = {};
        for (const a of agentsRes.items) {
          map[a.id] = a.name;
        }
        setAgentsMap(map);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load leads and compliance records");
      } finally {
        setLoading(false);
      }
    },
    [search, agentFilter]
  );

  useEffect(() => {
    void loadData(search, agentFilter);
  }, [loadData, search, agentFilter]);

  async function handleCreateLead(e: React.FormEvent) {
    e.preventDefault();
    setCreatingLead(true);
    setError(null);
    setNotice(null);
    try {
      await apiFetch<Lead>("/leads", {
        method: "POST",
        body: JSON.stringify({
          full_name: fullName.trim(),
          phone_e164: phone.trim(),
          email: email.trim() || null,
          company: company.trim() || null,
          preferred_language: preferredLanguage,
          timezone: timezone.trim() || "Asia/Kolkata",
          assigned_agent_id: assignedAgentId || null,
          grant_consent: grantConsent,
          consent_source: consentSource.trim() || "manual_dashboard",
        }),
      });
      setFullName("");
      setPhone("");
      setEmail("");
      setCompany("");
      setAssignedAgentId("");
      setNotice("Lead created.");
      await loadData(search, agentFilter);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create lead");
    } finally {
      setCreatingLead(false);
    }
  }

  async function handleGrantConsent(leadId: string) {
    setError(null);
    setNotice(null);
    try {
      await apiFetch(`/leads/${leadId}/consent`, {
        method: "POST",
        body: JSON.stringify({
          granted: true,
          source: "operator_verified_opt_in",
        }),
      });
      setNotice("Voice calling consent recorded.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to record consent");
    }
  }

  async function handleOptOutLead(leadId: string) {
    setError(null);
    setNotice(null);
    try {
      await apiFetch(`/leads/${leadId}/opt-out`, {
        method: "POST",
        body: JSON.stringify({ reason: "manual" }),
      });
      setNotice("Lead marked as opted out and added to DND suppression list.");
      await loadData(search);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to opt out lead");
    }
  }

  async function handleAddSuppression(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    try {
      await apiFetch("/leads/compliance/suppressions", {
        method: "POST",
        body: JSON.stringify({
          phone_e164: supPhone.trim(),
          reason: supReason,
        }),
      });
      setSupPhone("");
      setNotice("Phone number added to DND suppression list.");
      await loadData(search);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add suppression entry");
    }
  }

  async function handleDeleteSuppression(id: string) {
    setError(null);
    setNotice(null);
    try {
      await apiFetch(`/leads/compliance/suppressions/${id}`, { method: "DELETE" });
      setNotice("Suppression entry removed.");
      await loadData(search);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to remove suppression entry");
    }
  }

  async function handleComplianceCheck(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setCheckResult(null);
    try {
      const res = await apiFetch<ComplianceCheckResult>("/leads/compliance/check", {
        method: "POST",
        body: JSON.stringify({
          phone_e164: checkPhone.trim(),
          call_type: checkType,
        }),
      });
      setCheckResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Compliance evaluation failed");
    }
  }

  async function handleCsvImport(e: React.FormEvent) {
    e.preventDefault();
    if (!csvFile) return;
    setImportingCsv(true);
    setError(null);
    setNotice(null);
    setImportResult(null);
    try {
      const formData = new FormData();
      formData.append("file", csvFile);
      formData.append("default_grant_consent", String(csvGrantConsent));
      formData.append("default_consent_source", csvConsentSource.trim() || "csv_bulk_upload");
      formData.append("skip_duplicates", String(csvSkipDuplicates));
      const res = await apiFetch<LeadImportResult>("/leads/import", {
        method: "POST",
        body: formData,
      });
      setImportResult(res);
      setCsvFile(null);
      setNotice(
        `CSV imported: ${res.created_count} created, ${res.skipped_count} skipped, ${res.error_count} errors.`
      );
      await loadData(search);
    } catch (err) {
      setError(err instanceof Error ? err.message : "CSV import failed");
    } finally {
      setImportingCsv(false);
    }
  }

  async function handleScheduleCallback(e: React.FormEvent) {
    e.preventDefault();
    if (!cbLeadId || !cbScheduledFor) return;
    setSchedulingCallback(true);
    setError(null);
    setNotice(null);
    try {
      await apiFetch<CallbackSchedule>(`/leads/${cbLeadId}/callbacks`, {
        method: "POST",
        body: JSON.stringify({
          scheduled_for: new Date(cbScheduledFor).toISOString(),
          timezone: "Asia/Kolkata",
          notes: cbNotes.trim() || null,
        }),
      });
      setCbNotes("");
      setCbScheduledFor("");
      setNotice("Callback scheduled.");
      await loadData(search);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to schedule callback");
    } finally {
      setSchedulingCallback(false);
    }
  }

  async function handleUpdateCallbackStatus(
    callbackId: string,
    status: "completed" | "cancelled" | "missed"
  ) {
    setError(null);
    setNotice(null);
    try {
      await apiFetch<CallbackSchedule>(`/leads/callbacks/${callbackId}`, {
        method: "PATCH",
        body: JSON.stringify({ status }),
      });
      setNotice(`Callback marked ${status}.`);
      await loadData(search);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update callback");
    }
  }

  async function handleDpdpErase(lead: Lead) {
    if (
      !window.confirm(
        `Permanently erase PII, transcripts, and call recordings for ${lead.full_name} (${lead.phone_e164}) under DPDP Act?`
      )
    ) {
      return;
    }
    setError(null);
    setNotice(null);
    try {
      const res = await apiFetch<LeadErasureResult>(`/leads/${lead.id}/erase`, {
        method: "POST",
        body: JSON.stringify({ reason: "operator_dpdp_erasure", preserve_suppression_hash: false }),
      });
      setNotice(
        `DPDP erasure complete: ${res.anonymized_calls} calls anonymized, ${res.redacted_transcripts} transcripts redacted, ${res.deleted_recordings} recordings deleted.`
      );
      await loadData(search);
    } catch (err) {
      setError(err instanceof Error ? err.message : "DPDP erasure failed");
    }
  }

  async function handleRetentionSweep() {
    setError(null);
    setNotice(null);
    try {
      const res = await apiFetch<RetentionSweepResult>("/leads/compliance/retention-sweep", {
        method: "POST",
      });
      setNotice(
        `Retention sweep complete: ${res.expired_recordings_deleted} expired recordings purged, ${res.redacted_transcripts} transcripts redacted.`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Retention sweep failed");
    }
  }

  return (
    <AppShell
      title="Leads, Consent & DND Compliance"
      subtitle="Manage prospect consent history, TRAI/DPDP suppression lists, and verify pre-dial eligibility"
      actions={
        <button
          type="button"
          onClick={handleRetentionSweep}
          className="rounded-lg border border-[#e5e7eb] bg-white px-3 py-1.5 text-[12px] font-medium text-gray-800 hover:bg-gray-50 shadow-2xs transition cursor-pointer"
        >
          Run DPDP Retention Sweep
        </button>
      }
    >
      {error && (
        <div className="mb-5 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-[12.5px] text-rose-700">
          {error}
        </div>
      )}
      {notice && (
        <div className="mb-5 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-[12.5px] text-emerald-700">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <div className="space-y-5">
          <div className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
            <div className="mb-3.5 flex items-center gap-2">
              <Plus className="h-4 w-4 text-gray-700" />
              <h2 className="text-[13px] font-semibold text-gray-900">Create Lead</h2>
            </div>

            <form onSubmit={handleCreateLead} className="space-y-3">
              <div>
                <label className="mb-1 block text-[11.5px] font-medium text-gray-700">Full Name</label>
                <input
                  required
                  type="text"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Rohan Mehta"
                  className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                />
              </div>

              <div>
                <label className="mb-1 block text-[11.5px] font-medium text-gray-700">
                  Phone (E.164)
                </label>
                <input
                  required
                  type="text"
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  placeholder="+919876543210"
                  className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] font-mono focus:border-gray-400 focus:outline-none"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-[11.5px] font-medium text-gray-700">Language</label>
                  <select
                    value={preferredLanguage}
                    onChange={(e) => setPreferredLanguage(e.target.value)}
                    className="w-full rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                  >
                    <option value="en">English</option>
                    <option value="hi">Hindi</option>
                    <option value="hinglish">Hinglish</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-[11.5px] font-medium text-gray-700">Timezone</label>
                  <input
                    type="text"
                    value={timezone}
                    onChange={(e) => setTimezone(e.target.value)}
                    className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-[11.5px] font-medium text-gray-700">Email</label>
                  <input
                    type="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="rohan@acme.in"
                    className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11.5px] font-medium text-gray-700">Company</label>
                  <input
                    type="text"
                    value={company}
                    onChange={(e) => setCompany(e.target.value)}
                    placeholder="Acme Corp"
                    className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                  />
                </div>
              </div>

              <div>
                <label className="mb-1 block text-[11.5px] font-medium text-gray-700">
                  Assigned AI Agent (Isolation)
                </label>
                <select
                  value={assignedAgentId}
                  onChange={(e) => setAssignedAgentId(e.target.value)}
                  className="w-full rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                >
                  <option value="">Unassigned (Shared across organization)</option>
                  {agents.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name} ({a.status})
                    </option>
                  ))}
                </select>
              </div>

              <label className="flex items-center gap-2 pt-1 text-[12px] text-gray-700">
                <input
                  type="checkbox"
                  checked={grantConsent}
                  onChange={(e) => setGrantConsent(e.target.checked)}
                  className="rounded border-gray-300"
                />
                Record explicit outbound voice consent on creation
              </label>

              {grantConsent && (
                <input
                  type="text"
                  value={consentSource}
                  onChange={(e) => setConsentSource(e.target.value)}
                  placeholder="Consent source (e.g. web_form_opt_in)"
                  className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12px] focus:border-gray-400 focus:outline-none"
                />
              )}

              <button
                type="submit"
                disabled={creatingLead}
                className="w-full rounded-lg bg-black px-4 py-2 text-[12px] font-medium text-white hover:bg-gray-800 shadow-2xs transition cursor-pointer disabled:opacity-50"
              >
                {creatingLead ? "Saving..." : "Save Lead"}
              </button>
            </form>
          </div>

          <div className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
            <div className="mb-3 flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-gray-700" />
              <h2 className="text-[13px] font-semibold text-gray-900">Pre-Dial Compliance Check</h2>
            </div>

            <form onSubmit={handleComplianceCheck} className="space-y-3">
              <input
                required
                type="text"
                value={checkPhone}
                onChange={(e) => setCheckPhone(e.target.value)}
                placeholder="+919876543210"
                className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] font-mono focus:border-gray-400 focus:outline-none"
              />
              <select
                value={checkType}
                onChange={(e) => setCheckType(e.target.value as typeof checkType)}
                className="w-full rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
              >
                <option value="promotional_140">Promotional (TRAI 140)</option>
                <option value="transactional_160">Transactional (TRAI 160)</option>
                <option value="internal_test">Internal Test</option>
              </select>
              <button
                type="submit"
                className="w-full rounded-lg border border-[#e5e7eb] bg-gray-100 px-3 py-1.5 text-[12px] font-medium text-gray-800 hover:bg-gray-200 transition cursor-pointer"
              >
                Evaluate Compliance Gate
              </button>
            </form>

            {checkResult && (
              <div
                className={`mt-3 rounded-lg border p-3 text-[12px] ${
                  checkResult.allowed
                    ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                    : "border-rose-200 bg-rose-50 text-rose-900"
                }`}
              >
                <p className="font-semibold">
                  {checkResult.allowed ? "ALLOWED to dial" : "BLOCKED by compliance gate"}
                </p>
                <p className="mt-1">Window: {checkResult.calling_window_detail}</p>
                <p>
                  Consent: {checkResult.has_valid_consent ? "Yes" : "No"} · Suppressed:{" "}
                  {checkResult.is_suppressed ? "Yes" : "No"} · Trunk Ready:{" "}
                  {checkResult.trunk_available ? "Yes" : "No"}
                </p>
                {checkResult.reasons.length > 0 && (
                  <ul className="mt-1 list-disc pl-4">
                    {checkResult.reasons.map((r, i) => (
                      <li key={i}>{r}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </div>

          <div className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
            <div className="mb-3 flex items-center gap-2">
              <Upload className="h-4 w-4 text-gray-700" />
              <h2 className="text-[13px] font-semibold text-gray-900">Import Leads (CSV)</h2>
            </div>
            <p className="mb-3 text-[11.5px] text-gray-500">
              Columns: <code>full_name</code>, <code>phone_e164</code> (required), optional{" "}
              <code>email</code>, <code>company</code>, <code>preferred_language</code>,{" "}
              <code>timezone</code>, <code>grant_consent</code>, <code>consent_source</code>.
            </p>
            <form onSubmit={handleCsvImport} className="space-y-3">
              <input
                required
                type="file"
                accept=".csv,text/csv"
                onChange={(e) => setCsvFile(e.target.files?.[0] ?? null)}
                className="w-full rounded-lg border border-gray-200 bg-gray-50 px-2.5 py-2 text-[12px] text-gray-700"
              />
              <label className="flex items-center gap-2 text-[12px] text-gray-700">
                <input
                  type="checkbox"
                  checked={csvGrantConsent}
                  onChange={(e) => setCsvGrantConsent(e.target.checked)}
                  className="rounded border-gray-300"
                />
                Default consent granted for rows omitting <code>grant_consent</code>
              </label>
              {csvGrantConsent && (
                <input
                  type="text"
                  value={csvConsentSource}
                  onChange={(e) => setCsvConsentSource(e.target.value)}
                  placeholder="Default consent source"
                  className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12px] focus:border-gray-400 focus:outline-none"
                />
              )}
              <label className="flex items-center gap-2 text-[12px] text-gray-700">
                <input
                  type="checkbox"
                  checked={csvSkipDuplicates}
                  onChange={(e) => setCsvSkipDuplicates(e.target.checked)}
                  className="rounded border-gray-300"
                />
                Skip duplicate phone numbers
              </label>
              <button
                type="submit"
                disabled={importingCsv || !csvFile}
                className="w-full rounded-lg bg-black px-4 py-2 text-[12px] font-medium text-white hover:bg-gray-800 shadow-2xs transition cursor-pointer disabled:opacity-50"
              >
                {importingCsv ? "Importing..." : "Upload & Import CSV"}
              </button>
            </form>

            {importResult && (
              <div className="mt-3 rounded-lg border border-[#e5e7eb] bg-gray-50 p-3 text-[12px] text-gray-700">
                <p className="font-semibold text-gray-900">
                  Rows: {importResult.total_rows} · Created: {importResult.created_count} · Skipped:{" "}
                  {importResult.skipped_count} · Errors: {importResult.error_count}
                </p>
                {importResult.errors.length > 0 && (
                  <ul className="mt-1.5 max-h-28 space-y-0.5 overflow-y-auto text-[11px] text-rose-700">
                    {importResult.errors.slice(0, 10).map((err, i) => (
                      <li key={i}>
                        Row {err.row_number} ({err.phone_e164 ?? "-"}): {err.error}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </div>
        </div>

        <div className="lg:col-span-2 space-y-5">
          <div className="rounded-xl border border-[#e5e7eb] bg-white shadow-2xs">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#e5e7eb] px-5 py-3">
              <div className="flex items-center gap-2">
                <Users className="h-4 w-4 text-gray-500" />
                <h2 className="text-[13px] font-semibold text-gray-900">Leads ({leads.length})</h2>
              </div>
              <div className="flex items-center gap-2">
                <select
                  value={agentFilter}
                  onChange={(e) => setAgentFilter(e.target.value)}
                  className="rounded-lg border border-gray-200 bg-white px-2.5 py-1 text-[12px] text-gray-700 focus:border-gray-400 focus:outline-none"
                >
                  <option value="">All Agents</option>
                  {agents.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
                </select>
                <input
                  type="search"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Search name, phone, company..."
                  className="rounded-lg border border-gray-200 px-3 py-1 text-[12px] focus:border-gray-400 focus:outline-none"
                />
              </div>
            </div>

            {loading ? (
              <p className="p-6 text-center text-[12.5px] text-gray-500">Loading leads...</p>
            ) : leads.length === 0 ? (
              <p className="p-8 text-center text-[12.5px] text-gray-500">No leads created yet.</p>
            ) : (
              <div className="divide-y divide-gray-100">
                {leads.map((lead) => (
                  <div
                    key={lead.id}
                    className="flex flex-col gap-3 px-5 py-3 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-[13px] text-gray-900">{lead.full_name}</span>
                        <span className="font-mono text-[11.5px] text-gray-600">{lead.phone_e164}</span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10.5px] font-medium ${
                            lead.status === "opted_out"
                              ? "bg-rose-50 text-rose-700 border border-rose-200"
                              : "bg-gray-100 text-gray-700"
                          }`}
                        >
                          {lead.status}
                        </span>
                        {lead.assigned_agent_id && (
                          <span className="rounded-full bg-gray-100 border border-[#e5e7eb] px-2 py-0.5 text-[10.5px] font-medium text-gray-700">
                            {agentsMap[lead.assigned_agent_id] ?? "Assigned"}
                          </span>
                        )}
                      </div>
                      <p className="mt-0.5 text-[11.5px] text-gray-500">
                        {lead.company ?? "No company"} · Lang: {lead.preferred_language} ·{" "}
                        {lead.timezone}
                      </p>
                    </div>

                    <div className="flex items-center gap-1.5 flex-wrap">
                      <button
                        type="button"
                        onClick={() => setMemoryLead(lead)}
                        className="flex items-center gap-1 rounded-md border border-[#e5e7eb] bg-white px-2.5 py-1 text-[11.5px] font-medium text-gray-800 hover:bg-gray-50 shadow-2xs cursor-pointer transition"
                        title="View & manage 4-Tier conversational memory"
                      >
                        <Brain className="h-3 w-3 text-gray-600" />
                        Memory
                      </button>
                      <button
                        type="button"
                        onClick={() => handleGrantConsent(lead.id)}
                        className="rounded-md border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11.5px] font-medium text-emerald-700 hover:bg-emerald-100 cursor-pointer transition"
                      >
                        Grant Consent
                      </button>
                      <button
                        type="button"
                        onClick={() => handleOptOutLead(lead.id)}
                        className="rounded-md border border-rose-200 bg-white px-2.5 py-1 text-[11.5px] font-medium text-rose-700 hover:bg-rose-50 cursor-pointer transition"
                      >
                        Opt Out
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDpdpErase(lead)}
                        className="rounded-md border border-[#e5e7eb] bg-white px-2.5 py-1 text-[11.5px] font-medium text-gray-700 hover:bg-rose-50 hover:text-rose-700 cursor-pointer transition"
                        title="Permanently anonymize PII under DPDP Act 2023"
                      >
                        DPDP Erase
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="rounded-xl border border-[#e5e7eb] bg-white shadow-2xs">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#e5e7eb] px-5 py-3">
              <div className="flex items-center gap-2">
                <ShieldAlert className="h-4 w-4 text-rose-600" />
                <h2 className="text-[13px] font-semibold text-gray-900">
                  DND & Suppression List ({suppressions.length})
                </h2>
              </div>

              <form onSubmit={handleAddSuppression} className="flex flex-wrap items-center gap-2">
                <input
                  required
                  type="text"
                  value={supPhone}
                  onChange={(e) => setSupPhone(e.target.value)}
                  placeholder="+919876543210"
                  className="rounded-lg border border-gray-200 px-2.5 py-1 text-[12px] font-mono focus:border-gray-400 focus:outline-none"
                />
                <select
                  value={supReason}
                  onChange={(e) => setSupReason(e.target.value as typeof supReason)}
                  className="rounded-lg border border-gray-200 bg-white px-2.5 py-1 text-[12px] focus:border-gray-400 focus:outline-none"
                >
                  <option value="manual">Manual DND</option>
                  <option value="trai_dnd">TRAI DND</option>
                  <option value="user_voice_opt_out">Voice Opt-Out</option>
                  <option value="dtmf_opt_out">DTMF Press 9</option>
                </select>
                <button
                  type="submit"
                  className="rounded-lg bg-black px-3 py-1 text-[12px] font-medium text-white hover:bg-gray-800 cursor-pointer transition"
                >
                  Suppress
                </button>
              </form>
            </div>

            {suppressions.length === 0 ? (
              <p className="p-6 text-center text-[12px] text-gray-500">
                No phone numbers on suppression list.
              </p>
            ) : (
              <div className="divide-y divide-gray-100">
                {suppressions.map((sup) => (
                  <div
                    key={sup.id}
                    className="flex items-center justify-between gap-3 px-5 py-2.5 text-[12px]"
                  >
                    <div>
                      <span className="font-mono font-medium text-gray-900">
                        {sup.phone_e164}
                      </span>
                      <span className="ml-2 rounded bg-rose-50 px-2 py-0.5 text-[10.5px] font-medium text-rose-700">
                        {sup.reason}
                      </span>
                      <span className="ml-2 text-gray-400">
                        {new Date(sup.suppressed_at).toLocaleString()}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleDeleteSuppression(sup.id)}
                      className="rounded border border-[#e5e7eb] p-1 text-gray-500 hover:bg-rose-50 hover:text-rose-600 cursor-pointer"
                      title="Remove suppression entry"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="rounded-xl border border-[#e5e7eb] bg-white shadow-2xs">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#e5e7eb] px-5 py-3">
              <div className="flex items-center gap-2">
                <CalendarClock className="h-4 w-4 text-gray-700" />
                <h2 className="text-[13px] font-semibold text-gray-900">
                  Scheduled Callbacks ({callbacks.length})
                </h2>
              </div>
            </div>

            <form
              onSubmit={handleScheduleCallback}
              className="grid grid-cols-1 gap-2 border-b border-gray-100 px-5 py-3 sm:grid-cols-4"
            >
              <select
                required
                value={cbLeadId}
                onChange={(e) => setCbLeadId(e.target.value)}
                className="rounded-lg border border-gray-200 bg-white px-2.5 py-1.5 text-[12px] focus:border-gray-400 focus:outline-none"
              >
                <option value="">Select lead...</option>
                {leads.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.full_name} ({l.phone_e164})
                  </option>
                ))}
              </select>
              <input
                required
                type="datetime-local"
                value={cbScheduledFor}
                onChange={(e) => setCbScheduledFor(e.target.value)}
                className="rounded-lg border border-gray-200 px-2.5 py-1.5 text-[12px] focus:border-gray-400 focus:outline-none"
              />
              <input
                type="text"
                value={cbNotes}
                onChange={(e) => setCbNotes(e.target.value)}
                placeholder="Notes (optional)"
                className="rounded-lg border border-gray-200 px-2.5 py-1.5 text-[12px] focus:border-gray-400 focus:outline-none"
              />
              <button
                type="submit"
                disabled={schedulingCallback || !cbLeadId || !cbScheduledFor}
                className="rounded-lg bg-black px-3 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 cursor-pointer transition disabled:opacity-50"
              >
                {schedulingCallback ? "Saving..." : "Schedule Callback"}
              </button>
            </form>

            {callbacks.length === 0 ? (
              <p className="p-6 text-center text-xs text-slate-500">
                No follow-up callbacks scheduled yet.
              </p>
            ) : (
              <div className="divide-y divide-slate-100">
                {callbacks.map((cb) => {
                  const matchedLead = leads.find((l) => l.id === cb.lead_id);
                  return (
                    <div
                      key={cb.id}
                      className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 text-xs"
                    >
                      <div>
                        <span className="font-medium text-slate-900">
                          {matchedLead ? `${matchedLead.full_name} (${matchedLead.phone_e164})` : cb.lead_id}
                        </span>
                        <span className="ml-2 text-slate-500">
                          {new Date(cb.scheduled_for).toLocaleString()} ({cb.timezone})
                        </span>
                        <span
                          className={`ml-2 rounded-full px-2 py-0.5 text-[11px] font-medium ${
                            cb.status === "completed"
                              ? "bg-emerald-50 text-emerald-700"
                              : cb.status === "cancelled" || cb.status === "missed"
                                ? "bg-slate-100 text-slate-600"
                                : "bg-amber-50 text-amber-700"
                          }`}
                        >
                          {cb.status}
                        </span>
                        {cb.notes && <p className="mt-0.5 text-slate-500">{cb.notes}</p>}
                      </div>
                      {cb.status === "pending" && (
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => handleUpdateCallbackStatus(cb.id, "completed")}
                            className="rounded border border-emerald-200 bg-emerald-50 px-2 py-1 text-[11px] font-medium text-emerald-700 hover:bg-emerald-100"
                          >
                            Done
                          </button>
                          <button
                            type="button"
                            onClick={() => handleUpdateCallbackStatus(cb.id, "cancelled")}
                            className="rounded border border-slate-200 px-2 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-100"
                          >
                            Cancel
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* 4-Tier Memory Modal */}
      {memoryLead && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-xs animate-in fade-in duration-150">
          <div className="w-full max-w-4xl max-h-[90vh] overflow-hidden">
            <LeadMemoryCard
              leadId={memoryLead.id}
              phoneE164={memoryLead.phone_e164}
              leadName={memoryLead.full_name}
              onClose={() => setMemoryLead(null)}
            />
          </div>
        </div>
      )}
    </AppShell>
  );
}
