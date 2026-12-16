"use client";

import { useEffect, useState } from "react";
import { AskSettingsPanel } from "@/components/chat/AskSettingsPanel";
import { DocumentList } from "@/components/document/DocumentList";
import { UploadDropzone } from "@/components/document/UploadDropzone";
import { AppShell } from "@/components/layout/AppShell";
import { Button } from "@/components/ui/Button";
import { profileApi } from "@/features/profile/api";
import { useConversations } from "@/hooks/useConversations";
import { useDocuments } from "@/hooks/useDocuments";
import { useUpload } from "@/hooks/useUpload";
import { getStoredAuthUser } from "@/lib/authStorage";
import type { DocumentSummary } from "@/types/document";

export default function DocumentsPage() {
  const documents = useDocuments();
  const conversations = useConversations();
  const upload = useUpload((document) => {
    void documents.refresh();
    documents.setSelectedId(document.id);
  });
  const isDocumentAdmin = getStoredAuthUser()?.role === "admin";
  const [customAgentsMd, setCustomAgentsMd] = useState("");
  const [isSavingCustomAgents, setIsSavingCustomAgents] = useState(false);
  const [customAgentsError, setCustomAgentsError] = useState("");
  const [customAgentsNotice, setCustomAgentsNotice] = useState("");
  const [documentSelectionError, setDocumentSelectionError] = useState("");
  const selectedDocumentIds = conversations.activeConversation?.documentIds || [];

  useEffect(() => {
    profileApi
      .get()
      .then((profile) => {
        setCustomAgentsMd(profile.agents_md || "");
      })
      .catch((error: unknown) => {
        setCustomAgentsError(
          error instanceof Error ? error.message : "自定义提示词加载失败",
        );
      });
  }, []);

  async function saveCustomAgents() {
    setIsSavingCustomAgents(true);
    setCustomAgentsError("");
    setCustomAgentsNotice("");
    try {
      const savedProfile = await profileApi.patch({
        default_depth: "custom",
        agents_md: customAgentsMd,
      });
      setCustomAgentsMd(savedProfile.agents_md || "");
      setCustomAgentsNotice("自定义提示词已保存。");
    } catch (nextError) {
      setCustomAgentsError(
        nextError instanceof Error ? nextError.message : "自定义提示词保存失败",
      );
    } finally {
      setIsSavingCustomAgents(false);
    }
  }

  function toggleConversationDocument(document: DocumentSummary, selected: boolean) {
    const conversation = conversations.activeConversation;
    setDocumentSelectionError("");
    documents.setSelectedId(document.id);

    if (!conversation) {
      if (selected) {
        conversations.createConversation([document]);
      }
      return;
    }

    const nextDocumentIds = selected
      ? [...conversation.documentIds, document.id]
      : conversation.documentIds.filter((documentId) => documentId !== document.id);
    const uniqueDocumentIds = Array.from(new Set(nextDocumentIds));
    if (uniqueDocumentIds.length > 3) {
      setDocumentSelectionError("最多选择 3 个文档。");
      return;
    }

    const nextDocuments = uniqueDocumentIds
      .map((documentId) =>
        documents.documents.find((currentDocument) => currentDocument.id === documentId),
      )
      .filter((currentDocument): currentDocument is DocumentSummary =>
        Boolean(currentDocument),
      );
    conversations.setConversationDocuments(conversation.id, nextDocuments);
  }

  return (
    <AppShell>
      <div className="documents-grid">
        <div className="documents-column">
          <UploadDropzone
            disabled={upload.isUploading}
            locked={!isDocumentAdmin}
            onUpload={(file) => void upload.upload(file)}
          />
          {upload.error ? <p className="error-text">{upload.error}</p> : null}
          {documents.error ? <p className="error-text">{documents.error}</p> : null}
          {documents.processNotice ? (
            <p className="warning-text">{documents.processNotice}</p>
          ) : null}
          {documentSelectionError ? (
            <p className="error-text">{documentSelectionError}</p>
          ) : null}

          <section className="panel documents-panel">
            <div className="panel-heading">
              <div>
                <h2>文档队列</h2>
                <p className="panel-subtitle">勾选后绑定到当前对话，最多 3 个。</p>
              </div>
              <Button type="button" variant="ghost" onClick={() => void documents.refresh()}>
                刷新
              </Button>
            </div>
            <div className="documents-scroll" tabIndex={0} role="region" aria-label="文档队列列表">
              <DocumentList
                documents={documents.documents}
                focusedId={documents.selectedId}
                selectedIds={selectedDocumentIds}
                isLoading={documents.isLoading}
                onFocus={documents.setSelectedId}
                onToggle={toggleConversationDocument}
              />
            </div>
          </section>

          <section className="panel actions-panel">
            <Button
              type="button"
              variant="primary"
              disabled={
                !isDocumentAdmin || !documents.selectedId || documents.isProcessing
              }
              onClick={() => void documents.processSelected()}
            >
              {documents.isProcessing
                ? "解析中..."
                : isDocumentAdmin
                  ? "解析 / 更新知识库"
                  : "解析仅管理员可用"}
            </Button>
          </section>
        </div>

        <AskSettingsPanel
          conversation={conversations.activeConversation}
          customAgentsMd={customAgentsMd}
          isSavingCustomAgents={isSavingCustomAgents}
          customAgentsError={customAgentsError}
          customAgentsNotice={customAgentsNotice}
          onLevelChange={(level) => {
            if (conversations.activeConversation) {
              conversations.setConversationLevel(
                conversations.activeConversation.id,
                level,
              );
            }
          }}
          onChatModeChange={(chatMode) => {
            if (conversations.activeConversation) {
              conversations.setConversationChatMode(
                conversations.activeConversation.id,
                chatMode,
              );
            }
          }}
          onUseProfileChange={(useProfile) => {
            if (conversations.activeConversation) {
              conversations.setConversationUseProfile(
                conversations.activeConversation.id,
                useProfile,
              );
            }
          }}
          onUseMemoryChange={(useMemory) => {
            if (conversations.activeConversation) {
              conversations.setConversationUseMemory(
                conversations.activeConversation.id,
                useMemory,
              );
            }
          }}
          onCustomAgentsChange={(value) => {
            setCustomAgentsMd(value);
            setCustomAgentsError("");
            setCustomAgentsNotice("");
          }}
          onSaveCustomAgents={saveCustomAgents}
        />
      </div>
    </AppShell>
  );
}
