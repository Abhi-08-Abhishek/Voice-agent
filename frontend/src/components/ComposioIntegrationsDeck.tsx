"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Calendar,
  CheckCircle2,
  FileSpreadsheet,
  FolderGit2,
  HardDrive,
  Mail,
  RefreshCw,
} from "lucide-react";
import { apiFetch } from "@/lib/api";

interface ConnectedAccount {
  id: string;
  app_name: string;
  status: string;
}

interface ComposioStatus {
  is_configured: boolean;
  masked_key: string | null;
  connected_accounts: ConnectedAccount[];
  error?: string | null;
}

const SUPPORTED_APPS = [
  {
    key: "gmail",
    name: "Gmail",
    icon: Mail,
    scope: "Send confirmation & follow-up emails",
  },
  {
    key: "googlecalendar",
    name: "Google Calendar",
    icon: Calendar,
    scope: "Meeting scheduling & free slot lookup",
  },
  {
    key: "googledrive",
    name: "Google Drive",
    icon: HardDrive,
    scope: "Sales collateral & product deck search",
  },
  {
    key: "googlesheets",
    name: "Google Sheets",
    icon: FileSpreadsheet,
    scope: "Price catalog & lead answer logging",
  },
  {
    key: "office365",
    name: "Microsoft 365",
    icon: FolderGit2,
    scope: "Excel workbooks & Outlook sync",
  },
];

export function ComposioIntegrationsDeck() {
  const [status, setStatus] = useState<ComposioStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [connectingApp, setConnectingApp] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const fetchStatus = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiFetch<ComposioStatus>("/integrations/composio/status");
      setStatus(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load status");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchStatus();
  }, [fetchStatus]);

  async function handleConnectApp(appKey: string) {
    setConnectingApp(appKey);
    setError(null);
    setNotice(null);
    try {
      const res = await apiFetch<{ redirect_url?: string; connection_status?: string }>(
        `/integrations/composio/connect/${appKey}`,
        { method: "POST" }
      );
      if (res.redirect_url) {
        if (res.connection_status === "REDIRECT_DASHBOARD") {
          window.open(res.redirect_url, "_blank");
          setNotice("Opened Composio Connect Dashboard. Connect your Google/Microsoft account there, then return and click Sync.");
          return;
        }
        const width = 600;
        const height = 700;
        const left = window.screen.width / 2 - width / 2;
        const top = window.screen.height / 2 - height / 2;
        const popup = window.open(
          res.redirect_url,
          `composio_connect_${appKey}`,
          `width=${width},height=${height},top=${top},left=${left}`
        );

        const poll = setInterval(() => {
          if (!popup || popup.closed) {
            clearInterval(poll);
            void fetchStatus();
          }
        }, 1500);
      } else {
        setError("OAuth redirect URL not returned.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to initiate connection");
    } finally {
      setConnectingApp(null);
    }
  }

  function isAppConnected(appKey: string): boolean {
    if (!status?.connected_accounts) return false;
    return status.connected_accounts.some(
      (a) => a.app_name === appKey && a.status.toUpperCase() === "ACTIVE"
    );
  }

  return (
    <div className="mt-3 overflow-hidden rounded-xl border border-[#e5e7eb] bg-white">
      {notice && (
        <div className="flex items-center gap-2 border-b border-emerald-200 bg-emerald-50 px-3.5 py-2 text-[12px] text-emerald-700">
          <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {error && (
        <div className="border-b border-rose-200 bg-rose-50 px-3.5 py-2 text-[12px] text-rose-700">
          {error}
        </div>
      )}

      {/* Clean compact header */}
      <div className="flex items-center justify-between border-b border-[#e5e7eb] bg-gray-50/70 px-3.5 py-2">
        <span className="text-[12px] font-semibold text-gray-800">
          Connected Workspace Tools
        </span>

        <button
          type="button"
          onClick={fetchStatus}
          disabled={loading}
          title="Refresh connection status"
          className="inline-flex items-center gap-1 text-[11.5px] font-medium text-gray-500 hover:text-gray-900 disabled:opacity-50 cursor-pointer"
        >
          <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
          <span>Sync</span>
        </button>
      </div>

      {/* High-density compact rows */}
      <div className="divide-y divide-gray-100">
        {SUPPORTED_APPS.map((app) => {
          const connected = isAppConnected(app.key);
          const isConnecting = connectingApp === app.key;
          const Icon = app.icon;

          return (
            <div
              key={app.key}
              className="flex items-center justify-between px-3.5 py-2.5 transition-colors hover:bg-gray-50/60"
            >
              <div className="flex items-center gap-2.5 min-w-0">
                <Icon className="h-4 w-4 shrink-0 text-gray-500" />
                <div className="min-w-0">
                  <span className="text-[12.5px] font-medium text-gray-900">
                    {app.name}
                  </span>
                  <span className="hidden sm:inline text-[11px] text-gray-400 ml-2">
                    — {app.scope}
                  </span>
                </div>
              </div>

              <div className="flex items-center gap-3 shrink-0 ml-3">
                <span
                  className={`inline-flex items-center gap-1.5 text-[11px] font-medium ${
                    connected ? "text-emerald-700" : "text-gray-400"
                  }`}
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      connected ? "bg-emerald-500" : "bg-gray-300"
                    }`}
                  />
                  {connected ? "Connected" : "Not connected"}
                </span>

                <button
                  type="button"
                  disabled={!status?.is_configured || isConnecting}
                  onClick={() => handleConnectApp(app.key)}
                  className={`rounded-md px-2.5 py-1 text-[11.5px] font-medium transition disabled:opacity-50 cursor-pointer ${
                    connected
                      ? "border border-[#e5e7eb] bg-white text-gray-800 hover:bg-gray-50 shadow-2xs"
                      : "bg-black text-white hover:bg-gray-800 shadow-2xs"
                  }`}
                >
                  {isConnecting ? "Connecting..." : connected ? "Reconnect" : "Connect"}
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
