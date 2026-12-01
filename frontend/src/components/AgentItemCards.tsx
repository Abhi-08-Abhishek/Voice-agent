"use client";

import React from "react";
import { ExternalLink } from "lucide-react";
import type { ChatCard } from "@/lib/types";

/** Shared structured product/service/booking cards rendered in both Test Chat and Website Widget. */
export function AgentItemCards({
  cards,
  accentColor = "#111827",
}: {
  cards: ChatCard[];
  accentColor?: string;
}) {
  if (!cards || cards.length === 0) return null;

  return (
    <div className="mt-2 grid grid-cols-1 gap-2">
      {cards.map((card) => (
        <div
          key={card.entity_key}
          className="rounded-xl border border-[#e5e7eb] bg-[#fbfbfc] p-3 text-[12px] shadow-2xs"
        >
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-1.5">
                <p className="font-semibold text-gray-900 truncate">{card.title}</p>
                <span className="rounded bg-gray-200 px-1.5 py-0.5 text-[10px] font-mono uppercase text-gray-700">
                  {card.entity_type}
                </span>
              </div>
              <p className="mt-1 text-[11.5px] text-gray-600 line-clamp-2">{card.subtitle}</p>
            </div>

            <div className="shrink-0 text-right font-mono text-[11px]">
              {card.price !== null && card.price !== undefined && (
                <p className="font-semibold text-gray-900">
                  {card.currency || ""}
                  {card.price}
                </p>
              )}
              {card.in_stock !== null && card.in_stock !== undefined && (
                <p className={card.in_stock ? "text-emerald-700" : "text-rose-600"}>
                  {card.in_stock ? "In Stock" : "Out of Stock"}
                </p>
              )}
            </div>
          </div>

          {card.relations && card.relations.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1">
              {card.relations.slice(0, 3).map((rel, idx) => (
                <span
                  key={`${rel.entity_key}-${idx}`}
                  className="rounded border border-[#e5e7eb] bg-white px-1.5 py-0.5 text-[10px] font-mono text-gray-600"
                >
                  {rel.relation}: {rel.name || rel.entity_key}
                </span>
              ))}
            </div>
          )}

          {card.action_url && (
            <div className="mt-2.5">
              <a
                href={card.action_url}
                target="_blank"
                rel="noopener noreferrer"
                style={{ backgroundColor: accentColor }}
                className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1 text-[11px] font-medium text-white hover:opacity-90 transition"
              >
                <span>View / Action</span>
                <ExternalLink className="h-3 w-3" />
              </a>
            </div>
          )}
        </div>
      ))}
    </div>
  );
}
