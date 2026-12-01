"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  BookOpen,
  CheckCircle2,
  FileText,
  GitBranch,
  Plus,
  Search,
  Sparkles,
  Trash2,
  Upload,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import type {
  KnowledgeDocument,
  KnowledgeQueryResponse,
  KnowledgeSource,
  KnowledgeStorageMode,
  KnowledgeStoreRecommendation,
  PaginatedResponse,
} from "@/lib/types";

export default function KnowledgeBasePage() {
  const [sources, setSources] = useState<KnowledgeSource[]>([]);
  const [selectedSourceId, setSelectedSourceId] = useState<string>("");
  const [documents, setDocuments] = useState<KnowledgeDocument[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Create KB state
  const [newName, setNewName] = useState("");
  const [newDescription, setNewDescription] = useState("");
  const [newSourceType, setNewSourceType] = useState("document");
  const [newStorageMode, setNewStorageMode] = useState<KnowledgeStorageMode>("vector");
  const [recommendation, setRecommendation] = useState<KnowledgeStoreRecommendation | null>(null);
  const [recommending, setRecommending] = useState(false);
  const [creating, setCreating] = useState(false);

  // File upload + FAQ ingest
  const [uploading, setUploading] = useState(false);
  const [textTitle, setTextTitle] = useState("");
  const [textBody, setTextBody] = useState("");
  const [ingestingText, setIngestingText] = useState(false);

  // Unified Vector + Graph KB test console
  const [queryText, setQueryText] = useState("");
  const [filterCategory, setFilterCategory] = useState("");
  const [filterMaxPrice, setFilterMaxPrice] = useState("");
  const [inStockOnly, setInStockOnly] = useState(false);
  const [searching, setSearching] = useState(false);
  const [queryResult, setQueryResult] = useState<KnowledgeQueryResponse | null>(null);

  const loadSources = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiFetch<PaginatedResponse<KnowledgeSource>>(
        "/knowledge-bases?page_size=100",
      );
      setSources(res.items);
      if (res.items.length > 0) {
        setSelectedSourceId((prev) =>
          prev && res.items.some((s) => s.id === prev) ? prev : res.items[0].id,
        );
      } else {
        setSelectedSourceId("");
        setDocuments([]);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load knowledge bases");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadDocuments = useCallback(async (sourceId: string) => {
    if (!sourceId) {
      setDocuments([]);
      return;
    }
    try {
      const docs = await apiFetch<KnowledgeDocument[]>(
        `/knowledge-bases/${sourceId}/documents`,
      );
      setDocuments(docs);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load documents");
    }
  }, []);

  useEffect(() => {
    void loadSources();
  }, [loadSources]);

  useEffect(() => {
    setQueryResult(null);
    void loadDocuments(selectedSourceId);
  }, [selectedSourceId, loadDocuments]);

  async function handleRecommendStore(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setRecommending(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await apiFetch<KnowledgeStoreRecommendation>("/knowledge-bases/recommend-store", {
        method: "POST",
        body: form,
      });
      setRecommendation(res);
      setNewStorageMode(res.recommended_mode);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to inspect file");
    } finally {
      setRecommending(false);
      e.target.value = "";
    }
  }

  async function handleCreateSource(e: React.FormEvent) {
    e.preventDefault();
    setCreating(true);
    setError(null);
    setNotice(null);
    try {
      const created = await apiFetch<KnowledgeSource>("/knowledge-bases", {
        method: "POST",
        body: JSON.stringify({
          name: newName.trim(),
          description: newDescription.trim() || null,
          source_type: newSourceType,
          storage_mode: newStorageMode,
        }),
      });
      setNewName("");
      setNewDescription("");
      setSelectedSourceId(created.id);
      setNotice(`Created ${created.storage_mode} knowledge base "${created.name}".`);
      await loadSources();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create knowledge base");
    } finally {
      setCreating(false);
    }
  }

  async function handleDeleteSource(id: string) {
    setError(null);
    setNotice(null);
    try {
      await apiFetch(`/knowledge-bases/${id}`, { method: "DELETE" });
      setNotice("Knowledge base deleted.");
      await loadSources();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete knowledge base");
    }
  }

  async function handleFileUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file || !selectedSourceId) return;
    setUploading(true);
    setError(null);
    setNotice(null);
    try {
      const form = new FormData();
      form.append("file", file);
      const doc = await apiFetch<KnowledgeDocument>(
        `/knowledge-bases/${selectedSourceId}/documents`,
        {
          method: "POST",
          body: form,
        },
      );
      setNotice(`Indexed "${doc.filename}" into ${doc.chunk_count} chunks.`);
      await loadDocuments(selectedSourceId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to upload and index file");
    } finally {
      setUploading(false);
      e.target.value = "";
    }
  }

  async function handleTextIngest(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedSourceId) return;
    setIngestingText(true);
    setError(null);
    setNotice(null);
    try {
      const doc = await apiFetch<KnowledgeDocument>(
        `/knowledge-bases/${selectedSourceId}/ingest-text`,
        {
          method: "POST",
          body: JSON.stringify({
            title: textTitle.trim(),
            text_content: textBody.trim(),
          }),
        },
      );
      setTextTitle("");
      setTextBody("");
      setNotice(`Indexed "${doc.filename}" into ${doc.chunk_count} chunks.`);
      await loadDocuments(selectedSourceId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to ingest knowledge text");
    } finally {
      setIngestingText(false);
    }
  }

  async function handleDeleteDoc(docId: string) {
    if (!selectedSourceId) return;
    setError(null);
    try {
      await apiFetch(`/knowledge-bases/${selectedSourceId}/documents/${docId}`, {
        method: "DELETE",
      });
      await loadDocuments(selectedSourceId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete document");
    }
  }

  async function handleQuery(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedSourceId || !queryText.trim()) return;
    setSearching(true);
    setError(null);
    try {
      const maxPriceNum = filterMaxPrice.trim() ? Number(filterMaxPrice) : null;
      const res = await apiFetch<KnowledgeQueryResponse>(
        `/knowledge-bases/${selectedSourceId}/query`,
        {
          method: "POST",
          body: JSON.stringify({
            query: queryText.trim(),
            top_k: 5,
            min_score: 0.05,
            category: filterCategory.trim() || null,
            max_price: maxPriceNum !== null && !Number.isNaN(maxPriceNum) ? maxPriceNum : null,
            in_stock_only: inStockOnly,
            include_graph: true,
          }),
        },
      );
      setQueryResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Search query failed");
    } finally {
      setSearching(false);
    }
  }

  const selectedSource = sources.find((s) => s.id === selectedSourceId) ?? null;

  return (
    <AppShell
      title="Knowledge Bases (RAG)"
      subtitle="Upload company docs, pricing sheets, and FAQs for fast grounded answers during calls"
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
            <div className="mb-3 flex items-center gap-2">
              <Plus className="h-4 w-4 text-gray-700" />
              <h2 className="text-[13px] font-semibold text-gray-900">New Knowledge Base</h2>
            </div>
            <form onSubmit={handleCreateSource} className="space-y-3">
              <div>
                <label className="mb-1 block text-[11.5px] font-medium text-gray-700">Name</label>
                <input
                  type="text"
                  required
                  minLength={2}
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="Enterprise Pricing & FAQs"
                  className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                />
              </div>

              <div>
                <label className="mb-1 block text-[11.5px] font-medium text-gray-700">Type</label>
                <select
                  value={newSourceType}
                  onChange={(e) => setNewSourceType(e.target.value)}
                  className="w-full rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                >
                  <option value="document">Mixed Documents</option>
                  <option value="pdf">PDF Guides</option>
                  <option value="faq">FAQs</option>
                  <option value="markdown">Markdown / Docs</option>
                </select>
              </div>

              <div>
                <div className="mb-1 flex items-center justify-between">
                  <label className="text-[11.5px] font-medium text-gray-700">Storage Engine</label>
                  <label className="inline-flex items-center gap-1 text-[11px] font-medium text-gray-700 hover:text-black cursor-pointer">
                    <Sparkles className="h-3 w-3" />
                    <span>{recommending ? "Analyzing..." : "Auto-Recommend"}</span>
                    <input
                      type="file"
                      disabled={recommending}
                      accept=".csv,.json,.pdf,.docx,.txt,.md"
                      onChange={handleRecommendStore}
                      className="hidden"
                    />
                  </label>
                </div>
                <select
                  value={newStorageMode}
                  onChange={(e) => setNewStorageMode(e.target.value as KnowledgeStorageMode)}
                  className="w-full rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                >
                  <option value="vector">Vector Store (pgvector + Hybrid Text)</option>
                  <option value="neo4j_graph">Neo4j Graph DB (Catalog & Relations)</option>
                  <option value="hybrid">Hybrid (Vector + Neo4j Graph)</option>
                </select>

                {recommendation && (
                  <div className="mt-2 rounded-lg border border-[#e5e7eb] bg-[#fbfbfc] p-2.5 text-[11px] text-gray-700 space-y-1">
                    <p className="font-semibold text-gray-900">
                      Recommended: {recommendation.recommended_mode} ({recommendation.record_count} record{recommendation.record_count === 1 ? "" : "s"})
                    </p>
                    <p className="text-gray-600">{recommendation.reason}</p>
                    {recommendation.detected_columns.length > 0 && (
                      <p className="font-mono text-[10.5px] text-gray-500">
                        Columns: {recommendation.detected_columns.slice(0, 8).join(", ")}
                      </p>
                    )}
                    {!recommendation.has_neo4j_provider &&
                      recommendation.recommended_mode !== "vector" && (
                        <p className="text-amber-700">
                          Neo4j credentials missing —{" "}
                          <Link href="/settings?tab=providers" className="underline font-medium">
                            Configure Neo4j in Settings
                          </Link>
                        </p>
                      )}
                  </div>
                )}
              </div>

              <div>
                <label className="mb-1 block text-[11.5px] font-medium text-gray-700">
                  Description (optional)
                </label>
                <input
                  type="text"
                  value={newDescription}
                  onChange={(e) => setNewDescription(e.target.value)}
                  placeholder="2026 plans, SLAs, refund terms"
                  className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                />
              </div>

              <button
                type="submit"
                disabled={creating}
                className="w-full rounded-lg bg-black px-4 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 shadow-2xs transition cursor-pointer disabled:opacity-50"
              >
                {creating ? "Creating..." : "Create Knowledge Base"}
              </button>
            </form>
          </div>

          <div className="rounded-xl border border-[#e5e7eb] bg-white shadow-2xs">
            <div className="flex items-center gap-2 border-b border-[#e5e7eb] px-5 py-3">
              <BookOpen className="h-4 w-4 text-gray-500" />
              <h2 className="text-[13px] font-semibold text-gray-900">
                Collections ({sources.length})
              </h2>
            </div>

            {loading ? (
              <p className="p-5 text-[12px] text-gray-500">Loading collections...</p>
            ) : sources.length === 0 ? (
              <p className="p-5 text-[12px] text-gray-500">No knowledge bases created yet.</p>
            ) : (
              <div className="divide-y divide-gray-100">
                {sources.map((src) => {
                  const active = src.id === selectedSourceId;
                  return (
                    <div
                      key={src.id}
                      className={`flex items-center justify-between gap-2 px-4 py-2.5 transition ${
                        active ? "bg-[#e5e7eb] text-gray-900" : "hover:bg-gray-50"
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => setSelectedSourceId(src.id)}
                        className="min-w-0 flex-1 text-left cursor-pointer"
                      >
                        <p className="truncate text-[12.5px] font-medium text-gray-900">{src.name}</p>
                        <p className="truncate text-[11px] font-mono text-gray-500">
                          {src.storage_mode || "vector"} · {src.source_type}
                        </p>
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDeleteSource(src.id)}
                        className="rounded p-1 text-gray-400 hover:bg-rose-50 hover:text-rose-600 cursor-pointer"
                        title="Delete knowledge base"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        <div className="space-y-5 lg:col-span-2">
          {!selectedSource ? (
            <div className="rounded-xl border border-dashed border-gray-200 bg-white p-10 text-center">
              <BookOpen className="mx-auto mb-2.5 h-7 w-7 text-gray-400" />
              <p className="text-[13px] font-medium text-gray-900">
                Create or select a Knowledge Base
              </p>
              <p className="mt-1 text-[12px] text-gray-500">
                Once created, upload PDF/DOCX/MD/TXT files or paste product FAQs, then attach it to any AI Voice Agent.
              </p>
            </div>
          ) : (
            <>
              <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
                <div className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
                  <div className="mb-2.5 flex items-center gap-2">
                    <Upload className="h-4 w-4 text-gray-700" />
                    <h3 className="text-[13px] font-semibold text-gray-900">Upload File</h3>
                  </div>
                  <p className="mb-3 text-[11.5px] text-gray-500">
                    Supported formats: PDF, DOCX, TXT, MD, CSV, JSON (max 15MB).
                  </p>
                  <label className="flex cursor-pointer flex-col items-center justify-center rounded-lg border border-dashed border-gray-300 bg-gray-50/70 px-4 py-6 text-center hover:bg-gray-100 transition">
                    <Upload className="mb-2 h-5 w-5 text-gray-500" />
                    <span className="text-[12px] font-medium text-gray-700">
                      {uploading ? "Uploading & indexing..." : "Click to upload document"}
                    </span>
                    <input
                      type="file"
                      disabled={uploading}
                      accept=".pdf,.docx,.txt,.md,.csv,.json"
                      onChange={handleFileUpload}
                      className="hidden"
                    />
                  </label>
                </div>

                <div className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
                  <h3 className="mb-3 text-[13px] font-semibold text-gray-900">
                    Quick Text / Policy Entry
                  </h3>
                  <form onSubmit={handleTextIngest} className="space-y-2.5">
                    <input
                      type="text"
                      required
                      minLength={2}
                      value={textTitle}
                      onChange={(e) => setTextTitle(e.target.value)}
                      placeholder="Document title (e.g. Refund Policy)"
                      className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12px] focus:border-gray-400 focus:outline-none"
                    />
                    <textarea
                      required
                      minLength={5}
                      rows={4}
                      value={textBody}
                      onChange={(e) => setTextBody(e.target.value)}
                      placeholder="Paste verified pricing tiers, FAQs, or product notes..."
                      className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12px] focus:border-gray-400 focus:outline-none"
                    />
                    <button
                      type="submit"
                      disabled={ingestingText}
                      className="w-full rounded-lg bg-black px-3 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 cursor-pointer transition disabled:opacity-50"
                    >
                      {ingestingText ? "Indexing..." : "Index Text"}
                    </button>
                  </form>
                </div>
              </div>

              <div className="rounded-xl border border-[#e5e7eb] bg-white shadow-2xs">
                <div className="flex items-center gap-2 border-b border-[#e5e7eb] px-5 py-3">
                  <FileText className="h-4 w-4 text-gray-500" />
                  <h3 className="text-[13px] font-semibold text-gray-900">
                    Indexed Documents in &quot;{selectedSource.name}&quot; ({documents.length})
                  </h3>
                </div>
                {documents.length === 0 ? (
                  <p className="p-5 text-[12px] text-gray-500">
                    No documents uploaded to this collection yet.
                  </p>
                ) : (
                  <div className="divide-y divide-gray-100">
                    {documents.map((doc) => (
                      <div
                        key={doc.id}
                        className="flex items-center justify-between px-5 py-2.5 text-[12px]"
                      >
                        <div>
                          <p className="font-medium text-gray-900">{doc.filename}</p>
                          <p className="text-gray-500 font-mono text-[11px]">
                            {doc.chunk_count} chunks · status: {doc.status}
                            {doc.error_message ? ` (${doc.error_message})` : ""}
                          </p>
                        </div>
                        <button
                          type="button"
                          onClick={() => handleDeleteDoc(doc.id)}
                          className="rounded border border-rose-200 p-1 text-rose-600 hover:bg-rose-50 cursor-pointer"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Search className="h-4 w-4 text-gray-700" />
                    <h3 className="text-[13px] font-semibold text-gray-900">
                      Knowledge Base Test Console (Vector + Neo4j Graph)
                    </h3>
                  </div>
                  <span className="rounded bg-gray-100 px-2 py-0.5 text-[11px] font-mono text-gray-700">
                    engine: {selectedSource.storage_mode || "vector"}
                  </span>
                </div>
                <form onSubmit={handleQuery} className="space-y-2.5">
                  <div className="flex gap-2">
                    <input
                      type="text"
                      required
                      value={queryText}
                      onChange={(e) => setQueryText(e.target.value)}
                      placeholder="Test a real customer question (e.g. running shoes under 3000 or return policy)"
                      className="flex-1 rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                    />
                    <button
                      type="submit"
                      disabled={searching}
                      className="rounded-lg bg-black px-4 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 cursor-pointer transition disabled:opacity-50"
                    >
                      {searching ? "Testing..." : "Test Query"}
                    </button>
                  </div>

                  {selectedSource.storage_mode !== "vector" && (
                    <div className="flex flex-wrap items-center gap-2 text-[11.5px]">
                      <input
                        type="text"
                        value={filterCategory}
                        onChange={(e) => setFilterCategory(e.target.value)}
                        placeholder="Category filter (optional)"
                        className="w-44 rounded-lg border border-gray-200 px-2.5 py-1 text-[11.5px] focus:border-gray-400 focus:outline-none"
                      />
                      <input
                        type="number"
                        min={0}
                        step="any"
                        value={filterMaxPrice}
                        onChange={(e) => setFilterMaxPrice(e.target.value)}
                        placeholder="Max price"
                        className="w-32 rounded-lg border border-gray-200 px-2.5 py-1 text-[11.5px] focus:border-gray-400 focus:outline-none"
                      />
                      <label className="flex items-center gap-1.5 text-gray-700">
                        <input
                          type="checkbox"
                          checked={inStockOnly}
                          onChange={(e) => setInStockOnly(e.target.checked)}
                          className="rounded border-gray-300"
                        />
                        In stock only
                      </label>
                    </div>
                  )}
                </form>

                {queryResult && (
                  <div className="mt-4 space-y-4">
                    <p className="text-[11.5px] text-gray-500">
                      Retrieval: <span className="font-medium text-gray-800">{queryResult.retrieval_mode}</span> · Total:{" "}
                      <span className="font-medium text-gray-800">{queryResult.rag_ms}ms</span>
                      {typeof queryResult.vector_ms === "number" && queryResult.vector_ms > 0
                        ? ` (Vector ${queryResult.vector_ms}ms)`
                        : ""}
                      {typeof queryResult.graph_ms === "number" && queryResult.graph_ms > 0
                        ? ` (Neo4j ${queryResult.graph_ms}ms)`
                        : ""}
                    </p>

                    {(queryResult.graph_matches?.length ?? 0) > 0 && (
                      <div className="space-y-2">
                        <div className="flex items-center gap-1.5 text-[12px] font-semibold text-gray-900">
                          <GitBranch className="h-3.5 w-3.5 text-gray-700" />
                          <span>Neo4j Graph Entities ({queryResult.graph_matches?.length})</span>
                        </div>
                        {queryResult.graph_matches?.map((g) => (
                          <div
                            key={g.entity_key}
                            className="rounded-lg border border-[#e5e7eb] bg-[#fbfbfc] p-3 text-[12px]"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="font-semibold text-gray-900">{g.name}</span>
                                <span className="rounded bg-gray-200 px-1.5 py-0.5 text-[10px] font-mono uppercase text-gray-700">
                                  {g.entity_type}
                                </span>
                                {g.category && (
                                  <span className="text-[11px] text-gray-500">{g.category}</span>
                                )}
                              </div>
                              <div className="flex items-center gap-2 font-mono text-[11px] text-gray-700">
                                {g.price !== null && g.price !== undefined && (
                                  <span>
                                    {g.currency || ""}
                                    {g.price}
                                  </span>
                                )}
                                {g.in_stock !== null && g.in_stock !== undefined && (
                                  <span className={g.in_stock ? "text-emerald-700" : "text-rose-600"}>
                                    {g.in_stock ? "In Stock" : "Out of Stock"}
                                  </span>
                                )}
                                <span>score {g.score.toFixed(3)}</span>
                              </div>
                            </div>
                            <p className="mt-1 text-gray-700">{g.summary}</p>
                            {g.relations.length > 0 && (
                              <div className="mt-2 flex flex-wrap gap-1.5">
                                {g.relations.map((rel, i) => (
                                  <span
                                    key={`${rel.entity_key}-${i}`}
                                    className="rounded-md border border-[#e5e7eb] bg-white px-2 py-0.5 text-[10.5px] font-mono text-gray-700"
                                  >
                                    {rel.relation} → {rel.name || rel.entity_key}
                                  </span>
                                ))}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    )}

                    <div className="space-y-2">
                      <p className="text-[12px] font-semibold text-gray-900">
                        Vector Chunks ({queryResult.matches.length})
                      </p>
                      {queryResult.matches.length === 0 ? (
                        <p className="rounded-lg bg-gray-50 p-3 text-[12px] text-gray-600">
                          No vector chunks matched above threshold.
                        </p>
                      ) : (
                        queryResult.matches.map((m) => (
                          <div
                            key={m.chunk_id}
                            className="rounded-lg border border-[#e5e7eb] bg-gray-50/70 p-3 text-[12px]"
                          >
                            <div className="mb-1 flex items-center justify-between font-semibold text-gray-800">
                              <span>
                                {m.filename} (chunk #{m.chunk_index})
                              </span>
                              <span className="font-mono text-[11px] text-gray-600">score {m.score.toFixed(3)}</span>
                            </div>
                            <p className="whitespace-pre-wrap text-gray-700">{m.content}</p>
                          </div>
                        ))
                      )}
                    </div>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </AppShell>
  );
}
