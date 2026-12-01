"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Check, CheckCircle2, Copy, ExternalLink, Globe, RefreshCw } from "lucide-react";
import { apiFetch } from "@/lib/api";
import type { AgentWidgetConfig, AgentWidgetSettings, WidgetMode } from "@/lib/types";

export function AgentWidgetPanel({ agentId, agentName }: { agentId: string; agentName: string }) {
  const [settings, setSettings] = useState<AgentWidgetSettings | null>(null);
  const [enabled, setEnabled] = useState(false);
  const [config, setConfig] = useState<AgentWidgetConfig>({
    mode: "both",
    title: agentName,
    subtitle: "Ask questions via chat or live voice",
    accent_color: "#111827",
    position: "bottom-right",
    allowed_domains: ["*"],
    collect_visitor_info: false,
  });
  const [domainsText, setDomainsText] = useState("*");
  const [saving, setSaving] = useState(false);
  const [rotating, setRotating] = useState(false);
  const [copied, setCopied] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadWidget = useCallback(async () => {
    try {
      const res = await apiFetch<AgentWidgetSettings>(`/agents/${agentId}/widget`);
      setSettings(res);
      setEnabled(res.widget_enabled);
      setConfig({
        mode: res.config.mode || "both",
        title: res.config.title || agentName,
        subtitle: res.config.subtitle || "Ask questions via chat or live voice",
        accent_color: res.config.accent_color || "#111827",
        position: res.config.position || "bottom-right",
        allowed_domains: res.config.allowed_domains?.length ? res.config.allowed_domains : ["*"],
        collect_visitor_info: Boolean(res.config.collect_visitor_info),
      });
      setDomainsText((res.config.allowed_domains || ["*"]).join(", "));
    } catch {
      // Initial fallback omitted cleanly
    }
  }, [agentId, agentName]);

  useEffect(() => {
    void loadWidget();
  }, [loadWidget]);

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const domains = domainsText
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await apiFetch<AgentWidgetSettings>(`/agents/${agentId}/widget`, {
        method: "PUT",
        body: JSON.stringify({
          widget_enabled: enabled,
          config: {
            ...config,
            allowed_domains: domains.length > 0 ? domains : ["*"],
          },
        }),
      });
      setSettings(res);
      setNotice("Website widget settings updated.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save widget settings");
    } finally {
      setSaving(false);
    }
  }

  async function handleRotateKey() {
    setRotating(true);
    setError(null);
    setNotice(null);
    try {
      const res = await apiFetch<AgentWidgetSettings>(`/agents/${agentId}/widget/rotate-key`, {
        method: "POST",
      });
      setSettings(res);
      setNotice("Rotated public widget key.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to rotate widget key");
    } finally {
      setRotating(false);
    }
  }

  const origin = typeof window !== "undefined" ? window.location.origin : "http://localhost:3000";
  const snippet = settings?.widget_key
    ? `<script src="${origin}/widget.js" data-agent-key="${settings.widget_key}" data-position="${config.position}" data-accent="${config.accent_color}" async></script>`
    : "";

  async function copySnippet() {
    if (!snippet) return;
    await navigator.clipboard.writeText(snippet);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  }

  return (
    <div className="mt-5 rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-[#e5e7eb] pb-3">
        <div className="flex items-center gap-2">
          <Globe className="h-4 w-4 text-gray-700" />
          <div>
            <h2 className="text-[13.5px] font-semibold text-gray-900">
              Website Integration (Chat &amp; Voice Widget)
            </h2>
            <p className="text-[11.5px] text-gray-500">
              After testing above, enable and paste one script tag onto any website.
            </p>
          </div>
        </div>

        <label className="flex items-center gap-2 text-[12px] font-medium text-gray-800 cursor-pointer">
          <input
            type="checkbox"
            checked={enabled}
            onChange={(e) => setEnabled(e.target.checked)}
            className="rounded border-gray-300"
          />
          <span>{enabled ? "Embed Enabled" : "Disabled"}</span>
        </label>
      </div>

      {error && (
        <div className="mb-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[12px] text-rose-700">
          {error}
        </div>
      )}
      {notice && (
        <div className="mb-3 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-[12px] text-emerald-700">
          <CheckCircle2 className="h-3.5 w-3.5" />
          <span>{notice}</span>
        </div>
      )}

      <form onSubmit={handleSave} className="space-y-4">
        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          <div>
            <label className="mb-1 block text-[11.5px] font-medium text-gray-700">Widget Mode</label>
            <select
              value={config.mode}
              onChange={(e) => setConfig((prev) => ({ ...prev, mode: e.target.value as WidgetMode }))}
              className="w-full rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12px] focus:outline-none"
            >
              <option value="both">Chat + Live Voice</option>
              <option value="chat">Text Chat Only</option>
              <option value="voice">Live Voice Only</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-[11.5px] font-medium text-gray-700">Header Title</label>
            <input
              type="text"
              value={config.title || ""}
              onChange={(e) => setConfig((prev) => ({ ...prev, title: e.target.value }))}
              className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12px] focus:outline-none"
            />
          </div>
          <div>
            <label className="mb-1 block text-[11.5px] font-medium text-gray-700">Brand Color</label>
            <input
              type="text"
              value={config.accent_color}
              onChange={(e) => setConfig((prev) => ({ ...prev, accent_color: e.target.value }))}
              placeholder="#111827"
              className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12px] font-mono focus:outline-none"
            />
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          <div>
            <label className="mb-1 block text-[11.5px] font-medium text-gray-700">
              Allowed Domains (comma-separated, * allows all during testing)
            </label>
            <input
              type="text"
              value={domainsText}
              onChange={(e) => setDomainsText(e.target.value)}
              placeholder="*, shop.example.com"
              className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12px] font-mono focus:outline-none"
            />
          </div>
          <div className="flex items-end">
            <label className="flex items-center gap-2 rounded-lg border border-gray-200 bg-[#fbfbfc] px-3 py-2 text-[12px] text-gray-700 w-full cursor-pointer">
              <input
                type="checkbox"
                checked={config.collect_visitor_info}
                onChange={(e) =>
                  setConfig((prev) => ({ ...prev, collect_visitor_info: e.target.checked }))
                }
                className="rounded border-gray-300"
              />
              Show Name / Phone / Email fields for Memory &amp; Leads
            </label>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="submit"
            disabled={saving}
            className="rounded-lg bg-black px-4 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 disabled:opacity-50 cursor-pointer"
          >
            {saving ? "Saving..." : "Save Widget Settings"}
          </button>
          {settings?.widget_key && (
            <button
              type="button"
              disabled={rotating}
              onClick={handleRotateKey}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#e5e7eb] bg-white px-3 py-1.5 text-[12px] font-medium text-gray-700 hover:bg-gray-50 cursor-pointer"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Rotate Key
            </button>
          )}
          {settings?.widget_key && enabled && (
            <a
              href={`/embed/${settings.widget_key}`}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#e5e7eb] bg-white px-3 py-1.5 text-[12px] font-medium text-gray-800 hover:bg-gray-50"
            >
              <span>Open Live Widget Preview</span>
              <ExternalLink className="h-3.5 w-3.5" />
            </a>
          )}
        </div>
      </form>

      {settings?.widget_key && (
        <div className="mt-4 rounded-lg border border-[#e5e7eb] bg-[#fbfbfc] p-3">
          <div className="mb-1.5 flex items-center justify-between">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">
              Website Embed Code
            </span>
            <button
              type="button"
              onClick={copySnippet}
              className="inline-flex items-center gap-1 rounded border border-[#e5e7eb] bg-white px-2 py-0.5 text-[11px] font-medium text-gray-700 hover:bg-gray-50 cursor-pointer"
            >
              {copied ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
              {copied ? "Copied" : "Copy Snippet"}
            </button>
          </div>
          <pre className="overflow-x-auto text-[11px] font-mono text-gray-800">{snippet}</pre>
        </div>
      )}
    </div>
  );
}
