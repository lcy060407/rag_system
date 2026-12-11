"use client";

import { useState } from "react";
import { MarkdownAnswer } from "./MarkdownAnswer";
import { sourceLabel } from "@/lib/format";
import type { SourceItem } from "@/types/document";

type CitationListProps = {
  sources?: SourceItem[];
  onSourceSelect?: (source: SourceItem) => void;
};

export function CitationList({ sources, onSourceSelect }: CitationListProps) {
  const [expanded, setExpanded] = useState(false);
  if (!sources?.length) return null;

  return (
    <section className="message-citations" aria-label="回答检索证据">
      <button type="button" className="message-citations-heading citation-toggle" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
        <span>{expanded ? "收起引用" : "展开引用"}</span>
        <strong>{sources.length}</strong>
      </button>
      {expanded && <>
      <div className="citation-list">
        {sources.map((source) => (
          <article className="citation-card" key={source.id}>
            <button type="button" className="citation-meta citation-source" disabled={!source.document_id} onClick={() => onSourceSelect?.(source)}>
              <strong>{source.document_name || source.document_id || "当前文档"}</strong>
              <span>{pageLabel(source)}</span>
              {typeof source.rank === "number" ? <span>#{source.rank}</span> : null}
              <span>{sourceLabel(source.type)}</span>
              {source.citation_mode ? (
                <span>{citationModeLabel(source.citation_mode)}</span>
              ) : null}
              {source.score_type ? <span>{scoreTypeLabel(source.score_type)}</span> : null}
              {source.match_method ? <span>{matchMethodLabel(source.match_method)}</span> : null}
            </button>
            <div className="citation-text"><MarkdownAnswer content={source.text} /></div>
          </article>
        ))}
      </div>
      </>}
    </section>
  );
}

function pageLabel(source: SourceItem) {
  if (typeof source.page !== "number") return "页码未识别";
  if (
    typeof source.page_end === "number" &&
    source.page_end > source.page
  ) {
    return `第 ${source.page}-${source.page_end} 页`;
  }
  return `第 ${source.page} 页`;
}

function matchMethodLabel(method: string) {
  if (method === "metadata") return "元数据命中";
  if (method === "hash") return "哈希命中";
  if (method === "substring") return "片段命中";
  if (method === "fuzzy") return "相似匹配";
  if (method === "fallback") return "片段回退";
  return method;
}

function citationModeLabel(mode: string) {
  if (mode === "retrieval_context") return "检索证据";
  if (mode === "storage_fallback") return "回退片段";
  return mode;
}

function scoreTypeLabel(scoreType: string) {
  if (scoreType === "retrieval_rank") return "检索排序";
  if (scoreType === "storage_fallback") return "非检索排序";
  if (scoreType === "rerank") return "重排分";
  if (scoreType === "match") return "匹配分";
  return scoreType;
}
