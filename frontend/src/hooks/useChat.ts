"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, parseApiError } from "@/lib/errors";
import { authorizedFetch, request } from "@/lib/api";
import { userStorageKey } from "@/lib/authStorage";
import { conversationsApi } from "@/features/conversations/api";
import { messageFromApi } from "@/features/conversations/types";
import type { ChatRequest, ChatResponse, ImageAssetPublic } from "@/types/api";
import type { AnswerLevel, ChatMessage, ChatMode } from "@/types/chat";
import type { SourceItem } from "@/types/document";

type ChatJob = {
  id: string; conversation_id: string; user_message_id: string; assistant_message_id: string;
  status: "running" | "completed" | "failed"; stage: string; answer: string;
  error?: string; revision: number; created_at: string; updated_at: string;
  sources: SourceItem[]; related_images: ImageAssetPublic[]; result?: ChatResponse;
};
type JobPayload = ChatRequest & { request_id: string; conversation_id: string };
type UseChatOptions = {
  conversationId: string;
  appendMessage: (conversationId: string, message: ChatMessage) => void;
};
type AskOptions = {
  question: string; conversationId: string; documentIds: string[]; level: AnswerLevel;
  chatMode: ChatMode; useProfile: boolean; useMemory: boolean;
};
export const CHAT_STAGES: Record<string, string> = {
  reading: "读取文档", retrieving: "检索重排", generating: "生成答案", completed: "完成", failed: "失败",
};
const outboxKey = (id: string) => userStorageKey(`rag-chat-outbox:${id}`);

export function useChat({ conversationId, appendMessage }: UseChatOptions) {
  const [jobs, setJobs] = useState<Record<string, ChatJob>>({});
  const [submitting, setSubmitting] = useState("");
  const [pendingConversation, setPendingConversation] = useState("");
  const [error, setError] = useState("");
  const [connectionNotice, setConnectionNotice] = useState("");
  const submittingRef = useRef(false);
  const revisions = useRef<Record<string, number>>({});

  const applyJob = useCallback((job: ChatJob) => {
    if ((revisions.current[job.id] ?? -1) > job.revision) return;
    revisions.current[job.id] = job.revision;
    setJobs(current => ({...current, [job.id]: job}));
    appendMessage(job.conversation_id, {
      ...messageFromApi({
        id: job.assistant_message_id, role: "assistant", content: job.answer,
        created_at: job.created_at, sources: job.result?.sources || job.sources,
        related_images: job.result?.related_images || job.related_images,
        inline_image_refs: job.result?.inline_image_refs, error: job.error,
      }),
      status: job.status === "running" ? "streaming" : job.status === "failed" ? "failed" : "sent",
      requestStage: job.stage, requestId: job.id,
    });
  }, [appendMessage]);

  useEffect(() => {
    if (!conversationId) return;
    let cancelled = false;
    let syncing = false;
    setError("");
    async function synchronize() {
      if (syncing) return;
      syncing = true;
      const syncStarted = Date.now();
      try {
        const pending = localStorage.getItem(outboxKey(conversationId));
        if (pending) {
          if (!cancelled) setPendingConversation(conversationId);
          let job: ChatJob;
          try {
            job = await request<ChatJob>("/api/chat/requests", {method:"POST", body:pending, signal: AbortSignal.timeout(10000)});
          } catch (reason) {
            if (reason instanceof ApiError && reason.status >= 400 && reason.status < 500) {
              localStorage.removeItem(outboxKey(conversationId));
              if (!cancelled) { setPendingConversation(""); setError(reason.message); }
              return;
            }
            throw reason;
          }
          localStorage.removeItem(outboxKey(conversationId));
          if (!cancelled) { setPendingConversation(""); applyJob(job); }
        }
        const [messages, requests] = await Promise.all([
          conversationsApi.messages(conversationId),
          request<ChatJob[]>(`/api/conversations/${encodeURIComponent(conversationId)}/requests`),
        ]);
        if (cancelled) return;
        setJobs(current => Object.fromEntries(Object.entries(current).filter(([,job]) =>
          job.conversation_id !== conversationId || Date.parse(job.created_at) > syncStarted || requests.some(remote => remote.id === job.id),
        )));
        // Completed messages first, then the authoritative partial/final job snapshots.
        messages.forEach(message => appendMessage(conversationId, messageFromApi(message)));
        requests.forEach(applyJob);
        setConnectionNotice("");
      } catch {
        if (!cancelled) setConnectionNotice("连接暂时中断，正在同步后台进度…");
      } finally { syncing = false; }
    }
    void synchronize();
    const retry = window.setInterval(synchronize, 5000);
    window.addEventListener("online", synchronize);
    return () => { cancelled = true; window.clearInterval(retry); window.removeEventListener("online", synchronize); };
  }, [conversationId, appendMessage, applyJob]);

  const activeJobs = Object.values(jobs).filter(job => job.conversation_id === conversationId);
  const runningIds = activeJobs.filter(job => job.status === "running").map(job => job.id).sort().join(",");
  useEffect(() => {
    if (!runningIds) return;
    const controllers = runningIds.split(",").map(id => {
      const controller = new AbortController();
      void consumeJobStream(id, applyJob, controller.signal)
        .then(() => setConnectionNotice(""))
        .catch(() => {
          if (!controller.signal.aborted) {
            setConnectionNotice("连接暂时中断，正在恢复已生成内容…");
          }
        });
      return controller;
    });
    return () => controllers.forEach(controller => controller.abort());
  }, [runningIds, applyJob]);

  async function ask(options: AskOptions) {
    if (pendingConversation === options.conversationId || submittingRef.current || activeJobs.some(job => job.status === "running")) return false;
    const question = options.question.trim();
    if (!question || !options.conversationId || !options.documentIds.length) {
      setError("请先选择可提问文档并填写问题。"); return false;
    }
    submittingRef.current = true;
    setSubmitting(options.conversationId);
    setError("");
    const payload: JobPayload = {
      question, request_id: crypto.randomUUID(), client_user_message_id: crypto.randomUUID(),
      conversation_id: options.conversationId, document_ids: options.documentIds,
      document_id: options.documentIds[0], level: options.level, mode: "hybrid",
      vlm_enhanced: options.chatMode === "fast_text" ? false : "auto",
      use_profile: options.useProfile, use_memory: options.useMemory,
    };
    try {
      // Save before POST: a lost acknowledgement can be retried with the same ID.
      localStorage.setItem(outboxKey(options.conversationId), JSON.stringify(payload));
      setPendingConversation(options.conversationId);
      appendMessage(options.conversationId, {
        id: payload.client_user_message_id!, role:"user", content:question,
        createdAt:new Date().toISOString(), documentIds:options.documentIds,
        level:options.level, chatMode:options.chatMode, mode:"hybrid", status:"sent",
      });
      const job = await request<ChatJob>("/api/chat/requests", {method:"POST",body:JSON.stringify(payload), signal: AbortSignal.timeout(10000)});
      localStorage.removeItem(outboxKey(options.conversationId));
      setPendingConversation("");
      applyJob(job);
      return true;
    } catch (reason) {
      if (reason instanceof ApiError && reason.status >= 400 && reason.status < 500) {
        localStorage.removeItem(outboxKey(options.conversationId));
        setPendingConversation("");
        setError(reason.message);
        return false;
      }
      setConnectionNotice("请求确认暂未收到，正在恢复同一请求…");
      return true;
    } finally { submittingRef.current=false; setSubmitting(""); }
  }
  const latest = activeJobs.sort((a,b)=>b.created_at.localeCompare(a.created_at))[0];
  const isAsking = !!conversationId && (submitting === conversationId || pendingConversation === conversationId) || activeJobs.some(job=>job.status==="running");
  const statusMessage = connectionNotice || (latest ? CHAT_STAGES[latest.stage] : submitting ? "提交请求…" : "");
  return {isAsking, statusMessage, error, ask, clearError:()=>setError("")};
}

async function consumeJobStream(
  id: string,
  onJob: (job: ChatJob) => void,
  signal: AbortSignal,
) {
  const response = await authorizedFetch(
    `/api/chat/requests/${encodeURIComponent(id)}/events`,
    { headers: { Accept: "text/event-stream" }, signal },
  );
  if (!response.ok) throw await parseApiError(response);
  if (!response.body) throw new Error("浏览器不支持流式响应。");

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer = (buffer + decoder.decode(value, { stream: true })).replace(/\r\n/g, "\n");
    let boundary = buffer.indexOf("\n\n");
    while (boundary >= 0) {
      const block = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const lines = block.split("\n");
      const event = lines.find(line => line.startsWith("event:"))?.slice(6).trim();
      const data = lines
        .filter(line => line.startsWith("data:"))
        .map(line => line.slice(5).trimStart())
        .join("\n");
      if (event === "snapshot" && data) onJob(JSON.parse(data) as ChatJob);
      boundary = buffer.indexOf("\n\n");
    }
  }
}
