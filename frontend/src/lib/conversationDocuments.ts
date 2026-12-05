import type { Conversation } from "@/types/chat";
import type { DocumentSummary } from "@/types/document";

export function getBoundDocumentIssue(
  conversation: Conversation | null,
  documents: DocumentSummary[],
) {
  if (!conversation || conversation.documentIds.length === 0) return "";
  if (conversation.documentIds.length > 3) return "最多选择 3 个文档。";

  const missingDocuments: string[] = [];
  const notReadyDocuments: string[] = [];

  conversation.documentIds.forEach((documentId, index) => {
    const document = documents.find((item) => item.id === documentId);
    if (!document) {
      missingDocuments.push(conversation.documentNames[index] || documentId);
      return;
    }
    if (document.status !== "ready_for_chat") {
      notReadyDocuments.push(document.name);
    }
  });

  if (missingDocuments.length) {
    return `当前对话绑定的文档不存在：${formatDocumentNames(missingDocuments)}`;
  }
  if (notReadyDocuments.length) {
    return `当前对话绑定的文档未就绪：${formatDocumentNames(notReadyDocuments)}`;
  }
  return "";
}

export function formatDocumentNames(names: string[]) {
  const visibleNames = names.slice(0, 2).join("、");
  return names.length > 2 ? `${visibleNames} 等 ${names.length} 个` : visibleNames;
}
