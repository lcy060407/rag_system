"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { messageFromApi } from "@/features/conversations/types";
import { userStorageKey } from "@/lib/authStorage";
import { conversationsApi } from "@/features/conversations/api";
import {
  createConversationTitle,
  loadConversations,
  saveConversations,
  trimConversationMessages,
  trimConversations,
} from "@/lib/conversationStorage";
import type { AnswerLevel, ChatMessage, ChatMode, Conversation } from "@/types/chat";
import type { DocumentSummary } from "@/types/document";

const DEFAULT_LEVEL: AnswerLevel = "undergraduate";
const DEFAULT_CHAT_MODE: ChatMode = "multimodal";
const DEFAULT_RAG_MODE = "hybrid";
const DEFAULT_TITLE = "新对话";

export function useConversations() {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConversationId, setActiveConversationId] = useState("");
  const [hasLoaded, setHasLoaded] = useState(false);

  const [syncError, setSyncError] = useState("");

  useEffect(() => {
    let cancelled = false;
    const cached = loadConversations();
    setConversations(cached);
    const selectedId = localStorage.getItem(userStorageKey("rag-active-conversation")) || cached[0]?.id || "";
    setActiveConversationId(selectedId);
    setHasLoaded(true);
    async function sync() {
      try {
        let remote = await conversationsApi.list();
        const missing = cached.filter(c => !remote.some(r => r.id === c.id));
        if (missing.length) {
          await conversationsApi.importConversations(missing);
          remote = await conversationsApi.list();
        }
        const restored = await Promise.all(remote.map(async item => {
          const local = cached.find(c => c.id === item.id);
          const messages = await conversationsApi.messages(item.id);
          return {
            id: item.id, title: item.title, documentIds: item.document_ids,
            documentNames: item.document_ids.map(id => local?.documentNames[local.documentIds.indexOf(id)] || id),
            mode: item.mode, level: item.level as AnswerLevel, chatMode: item.chat_mode as ChatMode,
            useProfile: local?.useProfile ?? true, useMemory: local?.useMemory ?? false,
            createdAt: item.created_at, updatedAt: item.updated_at,
            messages: messages.map(messageFromApi),
          };
        }));
        if (cancelled) return;
        setConversations(current => trimConversations([
          ...restored.map(remote => {
            const local = current.find(c => c.id === remote.id);
            if (!local) return remote;
            const messages = new Map(remote.messages.map(m => [m.id, m]));
            // Preserve new messages created while the initial synchronization was in flight.
            local.messages.forEach(m => { if (!messages.has(m.id) || m.status === "streaming") messages.set(m.id, m); });
            return {...remote, ...local, messages: [...messages.values()].sort((a,b)=>Date.parse(a.createdAt) - Date.parse(b.createdAt))};
          }),
          ...current.filter(c => !restored.some(r => r.id === c.id)),
        ]));
        setActiveConversationId(current => current || restored[0]?.id || "");
        setSyncError("");
      } catch {
        if (!cancelled) setSyncError("暂时无法同步后台对话，联网后将自动重试。");
      }
    }
    void sync();
    window.addEventListener("online", sync);
    return () => { cancelled = true; window.removeEventListener("online", sync); };
  }, []);

  useEffect(() => {
    if (!hasLoaded) return;
    saveConversations(conversations);
    localStorage.setItem(userStorageKey("rag-active-conversation"), activeConversationId);
  }, [conversations, activeConversationId, hasLoaded]);

  const activeConversation = useMemo(
    () =>
      conversations.find((conversation) => conversation.id === activeConversationId) ||
      null,
    [activeConversationId, conversations],
  );

  const createConversation = useCallback((documents: DocumentSummary[] = []) => {
    const now = new Date().toISOString();
    const nextConversation: Conversation = {
      id: crypto.randomUUID(),
      title: DEFAULT_TITLE,
      documentIds: documents.map((document) => document.id),
      documentNames: documents.map((document) => document.name),
      mode: DEFAULT_RAG_MODE,
      chatMode: DEFAULT_CHAT_MODE,
      level: DEFAULT_LEVEL,
      useProfile: true,
      useMemory: false,
      messages: [],
      createdAt: now,
      updatedAt: now,
    };

    setConversations((current) => trimConversations([nextConversation, ...current]));
    setActiveConversationId(nextConversation.id);
    void conversationsApi.create(nextConversation).catch(() => undefined);
    return nextConversation.id;
  }, []);

  const selectConversation = useCallback((conversationId: string) => {
    setActiveConversationId(conversationId);
  }, []);

  const deleteConversation = useCallback((conversationId: string) => {
    void conversationsApi.remove(conversationId).catch(() => undefined);
    setConversations((current) => {
      const nextConversations = current.filter(
        (conversation) => conversation.id !== conversationId,
      );
      setActiveConversationId((currentActiveId) => {
        if (currentActiveId !== conversationId) return currentActiveId;
        return nextConversations[0]?.id || "";
      });
      return nextConversations;
    });
  }, []);

  const clearConversations = useCallback(() => {
    conversations.forEach((conversation) => {
      void conversationsApi.remove(conversation.id).catch(() => undefined);
    });
    setConversations([]);
    setActiveConversationId("");
  }, [conversations]);

  const updateConversation = useCallback(
    (
      conversationId: string,
      update: (conversation: Conversation) => Conversation,
    ) => {
      setConversations((current) =>
        trimConversations(
          current.map((conversation) =>
            conversation.id === conversationId ? update(conversation) : conversation,
          ),
        ),
      );
    },
    [],
  );

  const bindDocumentToConversation = useCallback(
    (conversationId: string, document: DocumentSummary) => {
      updateConversation(conversationId, (conversation) => {
        if (conversation.documentIds.includes(document.id)) return conversation;
        void conversationsApi
          .patch(conversationId, {
            document_ids: [...conversation.documentIds, document.id],
          })
          .catch(() => undefined);

        return {
          ...conversation,
          documentIds: [...conversation.documentIds, document.id],
          documentNames: [...conversation.documentNames, document.name],
          updatedAt: new Date().toISOString(),
        };
      });
    },
    [updateConversation],
  );

  const setConversationDocuments = useCallback(
    (conversationId: string, documents: DocumentSummary[]) => {
      void conversationsApi
        .patch(conversationId, {
          document_ids: documents.map((document) => document.id),
        })
        .catch(() => undefined);
      updateConversation(conversationId, (conversation) => ({
        ...conversation,
        documentIds: documents.map((document) => document.id),
        documentNames: documents.map((document) => document.name),
        updatedAt: new Date().toISOString(),
      }));
    },
    [updateConversation],
  );

  const appendMessage = useCallback(
    (conversationId: string, message: ChatMessage) => {
      updateConversation(conversationId, (conversation) => {
        const messages = trimConversationMessages([
          ...conversation.messages.filter(existing => existing.id !== message.id), message,
        ].sort((a, b) => Date.parse(a.createdAt) - Date.parse(b.createdAt)));
        const title =
          conversation.title === DEFAULT_TITLE && message.role === "user"
            ? createConversationTitle(message.content)
            : conversation.title;

        return {
          ...conversation,
          title,
          messages,
          updatedAt: new Date().toISOString(),
        };
      });
    },
    [updateConversation],
  );

  const updateMessage = useCallback(
    (
      conversationId: string,
      messageId: string,
      update: (message: ChatMessage) => ChatMessage,
    ) => {
      updateConversation(conversationId, (conversation) => ({
        ...conversation,
        messages: trimConversationMessages(
          conversation.messages.map((message) =>
            message.id === messageId ? update(message) : message,
          ),
        ),
        updatedAt: new Date().toISOString(),
      }));
    },
    [updateConversation],
  );

  const clearConversationMessages = useCallback(
    (conversationId: string) => {
      void conversationsApi.clearMessages(conversationId).catch(() => undefined);
      updateConversation(conversationId, (conversation) => ({
        ...conversation,
        messages: [],
        updatedAt: new Date().toISOString(),
      }));
    },
    [updateConversation],
  );

  const setConversationLevel = useCallback(
    (conversationId: string, level: AnswerLevel) => {
      void conversationsApi.patch(conversationId, { level }).catch(() => undefined);
      updateConversation(conversationId, (conversation) => ({
        ...conversation,
        level,
        updatedAt: new Date().toISOString(),
      }));
    },
    [updateConversation],
  );

  const setConversationChatMode = useCallback(
    (conversationId: string, chatMode: ChatMode) => {
      void conversationsApi
        .patch(conversationId, { chat_mode: chatMode })
        .catch(() => undefined);
      updateConversation(conversationId, (conversation) => ({
        ...conversation,
        chatMode,
        updatedAt: new Date().toISOString(),
      }));
    },
    [updateConversation],
  );

  const setConversationUseProfile = useCallback(
    (conversationId: string, useProfile: boolean) => {
      updateConversation(conversationId, (conversation) => ({
        ...conversation,
        useProfile,
        updatedAt: new Date().toISOString(),
      }));
    },
    [updateConversation],
  );

  const setConversationUseMemory = useCallback(
    (conversationId: string, useMemory: boolean) => {
      updateConversation(conversationId, (conversation) => ({
        ...conversation,
        useMemory,
        updatedAt: new Date().toISOString(),
      }));
    },
    [updateConversation],
  );

  return {
    conversations,
    syncError,
    activeConversation,
    activeConversationId,
    createConversation,
    selectConversation,
    deleteConversation,
    clearConversations,
    bindDocumentToConversation,
    setConversationDocuments,
    appendMessage,
    updateMessage,
    clearConversationMessages,
    setConversationLevel,
    setConversationChatMode,
    setConversationUseProfile,
    setConversationUseMemory,
  };
}
