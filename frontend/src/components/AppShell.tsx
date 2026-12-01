"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { UserButton } from "@clerk/nextjs";
import {
  Activity,
  BarChart3,
  BookOpen,
  Bot,
  Calendar,
  History,
  LayoutDashboard,
  LogOut,
  Megaphone,
  Menu,
  Radio,
  Settings as SettingsIcon,
  Users,
  X,
} from "lucide-react";
import { useAuth } from "./AuthProvider";

const NAV_ITEMS = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/agents", label: "AI Agents", icon: Bot },
  { href: "/knowledge", label: "Knowledge Base", icon: BookOpen },
  { href: "/leads", label: "Leads & DND", icon: Users },
  { href: "/campaigns", label: "Campaigns", icon: Megaphone },
  { href: "/calls/live", label: "Live Calls", icon: Radio },
  { href: "/approvals", label: "Action approvals", icon: Activity },
  { href: "/calls", label: "Call History", icon: History },
  { href: "/calendar", label: "Calendar", icon: Calendar },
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
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  useEffect(() => {
    setMobileNavOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!mobileNavOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMobileNavOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileNavOpen]);

  if (loading) {
    return (
      <div className="flex min-h-screen bg-white" aria-busy="true" aria-label="Loading workspace">
        <aside className="hidden w-64 shrink-0 flex-col border-r border-[#e5e7eb] bg-[#fbfbfc] p-4 md:flex">
          <div className="h-8 w-40 rounded-md bg-gray-200/80 animate-pulse" />
          <div className="mt-6 space-y-2">
            {Array.from({ length: 7 }).map((_, idx) => (
              <div key={idx} className="h-9 rounded-lg bg-gray-200/60 animate-pulse" />
            ))}
          </div>
        </aside>
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="flex h-14 items-center justify-between border-b border-[#e5e7eb] px-4 sm:px-6">
            <div className="h-5 w-44 rounded bg-gray-200/80 animate-pulse" />
            <div className="h-8 w-28 rounded-lg bg-gray-200/70 animate-pulse" />
          </header>
          <main className="flex-1 p-4 sm:px-6 sm:py-5">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {Array.from({ length: 4 }).map((_, idx) => (
                <div key={idx} className="h-24 rounded-xl border border-[#e5e7eb] bg-gray-50 animate-pulse" />
              ))}
            </div>
          </main>
        </div>
      </div>
    );
  }

  if (!user) {
    return null;
  }

  const renderSidebarContent = (isMobile = false) => (
    <>
      <div className="flex h-12 items-center justify-between gap-2.5 border-b border-[#e5e7eb] px-4">
        <div className="flex min-w-0 flex-1 items-center gap-2.5">
          <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-black text-white">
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
        {isMobile && (
          <button
            type="button"
            onClick={() => setMobileNavOpen(false)}
            aria-label="Close navigation menu"
            className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-lg text-gray-500 hover:bg-gray-100 hover:text-gray-900 cursor-pointer"
          >
            <X className="h-5 w-5" />
          </button>
        )}
      </div>

      <nav className="flex-1 space-y-0.5 overflow-y-auto p-2.5" aria-label="Primary navigation">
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
              onClick={isMobile ? () => setMobileNavOpen(false) : undefined}
              className={`flex items-center gap-2.5 rounded-lg px-3 ${
                isMobile ? "min-h-[44px] py-2.5" : "py-2"
              } text-[12.5px] transition cursor-pointer ${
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
          className={`flex w-full items-center justify-center gap-1.5 rounded-lg border border-[#e5e7eb] bg-white px-3 ${
            isMobile ? "min-h-[44px] py-2" : "py-1.5"
          } text-[12px] font-medium text-gray-800 hover:bg-gray-50 shadow-2xs transition cursor-pointer`}
        >
          <LogOut className="h-3.5 w-3.5 text-gray-600" />
          Sign out
        </button>
      </div>
    </>
  );

  return (
    <div className="flex min-h-screen bg-white text-gray-900 font-sans selection:bg-blue-500 selection:text-white">
      <aside className="hidden w-64 shrink-0 flex-col border-r border-[#e5e7eb] bg-[#fbfbfc] md:flex md:sticky md:top-0 md:h-screen text-[13px] text-gray-700 select-none">
        {renderSidebarContent(false)}
      </aside>

      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 flex md:hidden" role="dialog" aria-modal="true" aria-label="Workspace navigation">
          <button
            type="button"
            aria-label="Dismiss navigation menu"
            onClick={() => setMobileNavOpen(false)}
            className="fixed inset-0 bg-black/30"
          />
          <aside className="relative z-10 flex h-full w-72 max-w-[85vw] flex-col border-r border-[#e5e7eb] bg-[#fbfbfc] text-[13px] text-gray-700 shadow-lg">
            {renderSidebarContent(true)}
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col bg-white">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-[#e5e7eb] bg-white px-4 py-3 sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              aria-label="Open navigation menu"
              aria-expanded={mobileNavOpen}
              className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-lg border border-[#e5e7eb] text-gray-700 hover:bg-gray-100 md:hidden cursor-pointer"
            >
              <Menu className="h-5 w-5" />
            </button>
            <div className="min-w-0">
              <h1 className="truncate text-[15px] font-semibold text-gray-900">{title}</h1>
              {subtitle && <p className="truncate text-[12px] text-gray-500">{subtitle}</p>}
            </div>
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </header>

        <main className="flex-1 bg-white px-4 py-5 sm:px-6 text-[13px] text-gray-800 leading-relaxed">{children}</main>
      </div>
    </div>
  );
}
