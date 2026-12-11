"use client";

import { useState } from "react";
import { ChatPanel } from "@/components/chat/ChatPanel";
import { ConversationHistoryPanel } from "@/components/conversation/ConversationHistoryPanel";
import { AppShell } from "@/components/layout/AppShell";
import { profileApi } from "@/features/profile/api";
import { useChat } from "@/hooks/useChat";
import { useConversations } from "@/hooks/useConversations";
import { useDocuments } from "@/hooks/useDocuments";
import { getBoundDocumentIssue } from "@/lib/conversationDocuments";
import type { ProfileFeedbackRequest } from "@/features/profile/types";
import type { AnswerLevel, ChatMode } from "@/types/chat";
import type { DocumentSummary, SourceItem } from "@/types/document";

type CitationTarget = {
  documentId: string;
  page: number | null;
  pageEnd: number | null;
  sourceId: string;
};

export default function Home() {
  const documents = useDocuments();
  const conversations = useConversations();
  const chat = useChat({
    appendMessage: conversations.appendMessage,
    conversationId: conversations.activeConversationId,
  });
  const [citationTarget, setCitationTarget] = useState<CitationTarget | null>(null);
  const selectedDocumentIds = conversations.activeConversation?.documentIds || [];
  const selectedConversationDocuments = selectedDocumentIds
    .map((documentId) =>
      documents.documents.find((document) => document.id === documentId),
    )
    .filter((document): document is DocumentSummary => Boolean(document));
  const selectedDocumentNames = selectedDocumentIds.map((documentId, index) => {
    const document = documents.documents.find((item) => item.id === documentId);
    return (
      document?.name ||
      conversations.activeConversation?.documentNames[index] ||
      documentId
    );
  });
  const boundDocumentIssue = getBoundDocumentIssue(
    conversations.activeConversation,
    documents.documents,
  );

  function createConversation() {
    const defaultDocuments = selectedConversationDocuments.length
      ? selectedConversationDocuments
      : documents.selectedDocument?.status === "ready_for_chat"
        ? [documents.selectedDocument]
        : [];
    conversations.createConversation(defaultDocuments.slice(0, 3));
  }

  function selectConversation(conversationId: string) {
    const conversation = conversations.conversations.find(
      (item) => item.id === conversationId,
    );
    conversations.selectConversation(conversationId);

    const firstAvailableDocumentId = conversation?.documentIds.find((documentId) =>
      documents.documents.some((document) => document.id === documentId),
    );
    if (firstAvailableDocumentId) {
      documents.setSelectedId(firstAvailableDocumentId);
    }
  }

  async function ask(question: string, level: AnswerLevel, chatMode: ChatMode) {
    const conversation = conversations.activeConversation;
    if (!conversation || boundDocumentIssue) return false;

    conversations.setConversationLevel(conversation.id, level);
    conversations.setConversationChatMode(conversation.id, chatMode);
    return chat.ask({
      question,
      conversationId: conversation.id,
      documentIds: conversation.documentIds,
      level,
      chatMode,
      useProfile: conversation.useProfile,
      useMemory: conversation.useMemory,
    });
  }

  async function sendMessageFeedback(
    messageId: string,
    feedback: Omit<ProfileFeedbackRequest, "conversation_id" | "message_id">,
  ) {
    const conversation = conversations.activeConversation;
    if (!conversation) {
      throw new Error("请先选择一个对话。");
    }
    const response = await profileApi.feedback({
      conversation_id: conversation.id,
      message_id: messageId,
      ...feedback,
    });
    return response.created_memory_candidates.length;
  }

  function selectCitationSource(source: SourceItem) {
    if (!source.document_id) return;
    setCitationTarget({
      documentId: source.document_id,
      page: typeof source.page === "number" ? source.page : null,
      pageEnd: typeof source.page_end === "number" ? source.page_end : null,
      sourceId: source.id,
    });
    const documentExists = documents.documents.some(
      (document) => document.id === source.document_id,
    );
    if (documentExists) {
      documents.setSelectedId(source.document_id);
    }
  }

  return (
    <AppShell>
      {conversations.syncError ? <p className="error-text">{conversations.syncError}</p> : null}
      <div className="workspace-grid">
        <section className="main-column" aria-label="问答工作区">
          <ChatPanel
            conversation={conversations.activeConversation}
            selectedDocumentIds={selectedDocumentIds}
            selectedDocumentNames={selectedDocumentNames}
            boundDocumentIssue={boundDocumentIssue}
            isAsking={chat.isAsking}
            statusMessage={chat.statusMessage}
            isProcessing={documents.isProcessing}
            isWarmingUp={selectedDocumentIds.includes(documents.warmingDocumentId)}
            warmupError={documents.warmupError}
            onAsk={ask}
            onClearHistory={() => {
              if (conversations.activeConversation) {
                conversations.clearConversationMessages(conversations.activeConversation.id);
              }
            }}
            onMessageFeedback={sendMessageFeedback}
            onSourceSelect={selectCitationSource}
          />
          {chat.error ? <p className="error-text">{chat.error}</p> : null}
          {citationTarget ? (
            <p className="chat-status">{citationTargetLabel(citationTarget)}</p>
          ) : null}
        </section>

        <aside className="right-rail" aria-label="对话记录">
          <section className="panel conversation-panel">
            <ConversationHistoryPanel
              conversations={conversations.conversations}
              activeConversationId={conversations.activeConversationId}
              onCreate={createConversation}
              onSelect={selectConversation}
              onDelete={conversations.deleteConversation}
              onClearAll={conversations.clearConversations}
            />
          </section>
        </aside>
      </div>
    </AppShell>
  );
}

function citationTargetLabel(target: CitationTarget) {
  const page =
    target.page !== null
      ? pageRangeLabel(target.page, target.pageEnd)
      : "";
  return `已选中引用文档${page}`;
}

function pageRangeLabel(page: number, pageEnd: number | null) {
  if (pageEnd !== null && pageEnd > page) {
    return ` · 第 ${page}-${pageEnd} 页`;
  }
  return ` · 第 ${page} 页`;
}
