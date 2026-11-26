"use client";

import React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { UserButton } from "@clerk/nextjs";
import {
  Activity,
  BarChart3,
  BookOpen,
  Bot,
  History,
  LayoutDashboard,
  LogOut,
  Megaphone,
  Radio,
  Settings as SettingsIcon,
  Users,
} from "lucide-react";
import { useAuth } from "./AuthProvider";

const NAV_ITEMS = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/agents", label: "AI Agents", icon: Bot },
  { href: "/knowledge", label: "Knowledge Base", icon: BookOpen },
  { href: "/leads", label: "Leads & DND", icon: Users },
  { href: "/campaigns", label: "Campaigns", icon: Megaphone },
  { href: "/calls/live", label: "Live Calls", icon: Radio },
  { href: "/calls", label: "Call History", icon: History },
  { href: "/analytics", label: "Analytics", icon: BarChart3 },
  { href: "/settings", label: "Settings", icon: SettingsIcon },
];

export function AppShell({
  title,
  subtitle,
  actions,
  children,
}: {
  title: string;
  subtitle?: string;
  actions?: React.ReactNode;
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const { user, organization, loading, logout } = useAuth();

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-white text-[13px] text-gray-500">
        Loading workspace...
      </div>
    );
  }

  if (!user) {
    return null;
  }

  return (
    <div className="flex min-h-screen bg-white text-gray-900 font-sans selection:bg-blue-500 selection:text-white">
      <aside className="hidden w-64 shrink-0 flex-col border-r border-[#e5e7eb] bg-[#fbfbfc] md:flex text-[13px] text-gray-700 select-none">
        <div className="flex h-12 items-center gap-2.5 border-b border-[#e5e7eb] px-4">
          <div className="flex h-6 w-6 items-center justify-center rounded-md bg-black text-white shrink-0">
            <Activity className="h-3.5 w-3.5 text-white" />
          </div>
          <div className="min-w-0 flex-1">
            <p className="truncate text-[13px] font-semibold text-gray-900 leading-tight">
              VoiceSales OS
            </p>
            <p className="truncate text-[11px] text-gray-500 leading-tight">
              {organization?.name ?? "Workspace"}
            </p>
          </div>
        </div>

        <nav className="flex-1 space-y-0.5 p-2.5 overflow-y-auto">
          {NAV_ITEMS.map((item) => {
            const active =
              item.href === "/"
                ? pathname === "/"
                : item.href === "/calls"
                  ? pathname === "/calls" ||
                    (pathname.startsWith("/calls/") && !pathname.startsWith("/calls/live"))
                  : pathname === item.href || pathname.startsWith(`${item.href}/`);
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`flex items-center gap-2.5 rounded-lg px-3 py-2 text-[12.5px] transition cursor-pointer ${
                  active
                    ? "bg-[#e5e7eb] text-gray-900 font-medium shadow-2xs"
                    : "text-gray-600 hover:bg-gray-100 hover:text-gray-900"
                }`}
              >
                <Icon className={`h-4 w-4 shrink-0 ${active ? "text-gray-900" : "text-gray-500"}`} />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="border-t border-[#e5e7eb] p-3.5">
          <div className="mb-2.5 flex items-center justify-between gap-2">
            <div className="min-w-0 flex-1">
              <p className="truncate text-[12.5px] font-medium text-gray-900">{user.full_name}</p>
              <p className="truncate text-[11px] text-gray-500">
                {user.email} · {user.role}
              </p>
            </div>
            <UserButton />
          </div>
          <button
            type="button"
            onClick={logout}
            className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-[#e5e7eb] bg-white px-3 py-1.5 text-[12px] font-medium text-gray-800 hover:bg-gray-50 shadow-2xs transition cursor-pointer"
          >
            <LogOut className="h-3.5 w-3.5 text-gray-600" />
            Sign out
          </button>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col bg-white">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-[#e5e7eb] bg-white px-6 py-3">
          <div>
            <h1 className="text-[15px] font-semibold text-gray-900">{title}</h1>
            {subtitle && <p className="text-[12px] text-gray-500">{subtitle}</p>}
          </div>
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </header>

        <main className="flex-1 bg-white px-6 py-5 text-[13px] text-gray-800 leading-relaxed">{children}</main>
      </div>
    </div>
  );
}
