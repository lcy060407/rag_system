"use client";

import { answerDisplay } from "@/lib/answerDisplay";
import { CHAT_STAGES } from "@/hooks/useChat";

import {
  FormEvent,
  KeyboardEvent,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import {
  extractInlineImageIds,
  MarkdownAnswer,
} from "@/components/chat/MarkdownAnswer";
import { CitationList } from "@/components/chat/CitationList";
import { RelatedImages } from "@/components/chat/RelatedImages";
import { Button } from "@/components/ui/Button";
import type {
  AnswerLevel,
  ChatMode,
  ChatMessage,
  Conversation,
  RelatedImage,
} from "@/types/chat";
import type { SourceItem } from "@/types/document";

type ChatPanelProps = {
  conversation: Conversation | null;
  selectedDocumentIds: string[];
  selectedDocumentNames: string[];
  boundDocumentIssue?: string;
  isAsking: boolean;
  statusMessage?: string;
  isProcessing?: boolean;
  isWarmingUp?: boolean;
  warmupError?: string;
  onAsk: (
    question: string,
    level: AnswerLevel,
    chatMode: ChatMode,
  ) => Promise<boolean>;
  onClearHistory: () => void;
  onMessageFeedback: (
    messageId: string,
    feedback: MessageFeedbackPayload,
  ) => Promise<number>;
  onSourceSelect?: (source: SourceItem) => void;
};

type MessageFeedbackPayload = {
  rating?: "helpful" | "not_helpful";
  difficulty?: "too_easy" | "too_hard";
  style_feedback?: "needs_examples" | "needs_derivation" | "more_concise";
};

const EMPTY_MESSAGES: ChatMessage[] = [];

const SUGGESTION_PROMPTS = [
  "总结这篇文档的知识框架",
  "用通俗的语言解释一个核心概念",
  "出几道练习题检验我的理解",
  "文档里有哪些必须掌握的公式",
];

export function ChatPanel({
  conversation,
  selectedDocumentIds,
  selectedDocumentNames,
  boundDocumentIssue,
  isAsking,
  statusMessage,
  isProcessing,
  isWarmingUp,
  warmupError,
  onAsk,
  onClearHistory,
  onMessageFeedback,
  onSourceSelect,
}: ChatPanelProps) {
  const [question, setQuestion] = useState("");
  const [feedbackState, setFeedbackState] = useState<
    Record<string, { isSaving?: boolean; notice?: string; error?: string }>
  >({});
  const messageListRef = useRef<HTMLDivElement>(null);
  const followBottomRef = useRef(true);
  const lastConversationRef = useRef<string | undefined>(undefined);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const isSubmittingRef = useRef(false);
  const messages = conversation?.messages ?? EMPTY_MESSAGES;
  const level = conversation?.level || "undergraduate";
  const chatMode = conversation?.chatMode || "multimodal";
  const askDisabledReason = getAskDisabledReason({
    hasConversation: Boolean(conversation),
    selectedDocumentIds,
    isProcessing,
    boundDocumentIssue,
  });
  const canAsk = !askDisabledReason;
  const currentDocumentLabel = getSelectedDocumentsLabel(selectedDocumentNames);
  const placeholder = getPlaceholder({
    hasConversation: Boolean(conversation),
    selectedDocumentIds,
    isProcessing,
    boundDocumentIssue,
  });
  useEffect(() => {
    const element = messageListRef.current;
    if (!element) return;
    if (lastConversationRef.current !== conversation?.id) {
      lastConversationRef.current = conversation?.id;
      followBottomRef.current = true;
    }
    if (followBottomRef.current) element.scrollTo({ top: element.scrollHeight });
  }, [messages, conversation?.id]);

  useLayoutEffect(() => {
    resizeQuestionInput(textareaRef.current);
  }, [question]);

  async function submitQuestion() {
    const originalQuestion = question;
    const trimmedQuestion = originalQuestion.trim();
    if (!trimmedQuestion || !canAsk || isAsking || isSubmittingRef.current) return;

    followBottomRef.current = true;
    isSubmittingRef.current = true;
    setQuestion("");
    try {
      const didAsk = await onAsk(originalQuestion, level, chatMode);
      if (!didAsk) {
        setQuestion(originalQuestion);
      }
    } finally {
      isSubmittingRef.current = false;
      window.requestAnimationFrame(() => textareaRef.current?.focus());
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void submitQuestion();
  }

  function handleQuestionKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.nativeEvent.isComposing || event.key !== "Enter" || event.shiftKey) {
      return;
    }

    event.preventDefault();
    void submitQuestion();
  }

  async function submitFeedback(
    messageId: string,
    feedback: MessageFeedbackPayload,
  ) {
    setFeedbackState((current) => ({
      ...current,
      [messageId]: { isSaving: true },
    }));
    try {
      const createdCount = await onMessageFeedback(messageId, feedback);
      setFeedbackState((current) => ({
        ...current,
        [messageId]: {
          notice: createdCount
            ? `反馈已保存，生成 ${createdCount} 条候选记忆。`
            : "反馈已保存。",
        },
      }));
    } catch (nextError) {
      setFeedbackState((current) => ({
        ...current,
        [messageId]: {
          error: nextError instanceof Error ? nextError.message : "反馈失败。",
        },
      }));
    }
  }

  return (
    <section className="chat-panel">
      <header className="chat-panel-header">
        <div className="chat-headline">
          <div className="chat-title-block">
            <h2>知识问答</h2>
            <div className="chat-context-line">
              <span>已选择 {selectedDocumentIds.length} 个文档</span>
              <strong title={selectedDocumentNames.join("、") || "未选择文档"}>
                {currentDocumentLabel || "未选择文档"}
              </strong>
              <small>
                {conversation
                  ? `当前对话：${conversation.title}`
                  : "未新建对话时，小测验会尝试使用已保存记忆。"}
              </small>
            </div>
          </div>
          <Button
            type="button"
            variant="ghost"
            className="history-clear-button"
            disabled={!conversation || messages.length === 0}
            onClick={onClearHistory}
          >
            清空对话
          </Button>
        </div>

      </header>

      <div className="message-list" ref={messageListRef} onScroll={(event) => {
        const element = event.currentTarget;
        followBottomRef.current = element.scrollHeight - element.scrollTop - element.clientHeight < 64;
      }}>
        {messages.length === 0 ? (
          <div className="chat-hero">
            <span className="brand-seal" aria-hidden="true">
              RAG
            </span>
            <h2>智慧教学平台，为你答疑解惑</h2>
            <p>
              {conversation
                ? "基于你选择的课程文档，用你自己的节奏提问、小测、整理错题。"
                : "请先在右侧新建一个对话，再开始基于文档提问。"}
            </p>
            {conversation ? (
              <div className="chat-suggestions">
                {SUGGESTION_PROMPTS.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    className="chat-suggestion-chip"
                    disabled={!canAsk || isAsking}
                    onClick={() => {
                      setQuestion(prompt);
                      window.requestAnimationFrame(() =>
                        textareaRef.current?.focus(),
                      );
                    }}
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            ) : null}
          </div>
        ) : null}
        {conversation && isWarmingUp ? (
          <p className="chat-status">正在预热知识库...</p>
        ) : null}
        {conversation && warmupError ? (
          <p className="chat-status muted">{warmupError}</p>
        ) : null}
        {messages.map((message) => (
          <MessageBubble
            key={message.id}
            message={message}
            feedbackState={feedbackState[message.id]}
            onFeedback={(feedback) => void submitFeedback(message.id, feedback)}
            onSourceSelect={onSourceSelect}
          />
        ))}
      </div>

      <form className="question-form" onSubmit={submit}>
        <textarea
          ref={textareaRef}
          value={question}
          placeholder={placeholder}
          rows={2}
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={handleQuestionKeyDown}
          readOnly={isAsking}
        />
        <Button
          type="submit"
          variant="primary"
          disabled={isAsking || !question.trim() || !canAsk}
        >
          {isAsking ? "生成中..." : "生成回答"}
        </Button>
        {askDisabledReason ? <p className="composer-note">{askDisabledReason}</p> : null}
        {statusMessage ? <p className="chat-status composer-note">{statusMessage}</p> : null}
      </form>

    </section>
  );
}

function getAskDisabledReason({
  hasConversation,
  selectedDocumentIds,
  isProcessing,
  boundDocumentIssue,
}: {
  hasConversation: boolean;
  selectedDocumentIds: string[];
  isProcessing?: boolean;
  boundDocumentIssue?: string;
}) {
  if (!hasConversation) return "请先新建对话。";
  if (boundDocumentIssue) return boundDocumentIssue;
  if (!selectedDocumentIds.length) return "请至少选择一个可提问文档。";
  if (isProcessing) return "当前文档正在索引。";
  return "";
}

function getPlaceholder({
  hasConversation,
  selectedDocumentIds,
  isProcessing,
  boundDocumentIssue,
}: {
  hasConversation: boolean;
  selectedDocumentIds: string[];
  isProcessing?: boolean;
  boundDocumentIssue?: string;
}) {
  if (!hasConversation) return "请先新建对话。";
  if (boundDocumentIssue) return boundDocumentIssue;
  if (!selectedDocumentIds.length) return "请至少选择一个可提问文档。";
  if (isProcessing) return "当前文档正在索引。";
  if (selectedDocumentIds.length > 1) {
    return `输入关于这 ${selectedDocumentIds.length} 个文档的问题...`;
  }
  return "输入关于当前文档的问题...";
}

function getSelectedDocumentsLabel(documentNames: string[]) {
  if (!documentNames.length) return "";
  const visibleNames = documentNames.slice(0, 2).join("、");
  return documentNames.length > 2
    ? `${visibleNames} 等 ${documentNames.length} 个文档`
    : visibleNames;
}

function resizeQuestionInput(textarea: HTMLTextAreaElement | null) {
  if (!textarea) return;

  textarea.style.height = "auto";
  const styles = window.getComputedStyle(textarea);
  const lineHeight = Number.parseFloat(styles.lineHeight) || 24;
  const padding =
    Number.parseFloat(styles.paddingTop) + Number.parseFloat(styles.paddingBottom);
  const border =
    Number.parseFloat(styles.borderTopWidth) +
    Number.parseFloat(styles.borderBottomWidth);
  const minHeight = lineHeight * 2 + padding + border;
  const maxHeight = lineHeight * 6 + padding + border;
  const nextHeight = Math.min(Math.max(textarea.scrollHeight, minHeight), maxHeight);

  textarea.style.height = `${nextHeight}px`;
  textarea.style.overflowY = textarea.scrollHeight > maxHeight ? "auto" : "hidden";
}

function MessageBubble({
  message,
  feedbackState,
  onFeedback,
  onSourceSelect,
}: {
  message: ChatMessage;
  feedbackState?: { isSaving?: boolean; notice?: string; error?: string };
  onFeedback: (feedback: MessageFeedbackPayload) => void;
  onSourceSelect?: (source: SourceItem) => void;
}) {
  const displayContent = getContentWithInlineImages(message);
  const fallbackImages = getFallbackRelatedImages(message, displayContent);

  return (
    <article className={`message message-${message.role}`} data-request-id={message.requestId}>
      <div className="message-role">{message.role === "user" ? "你" : "AI 助教"}</div>
      {message.role === "assistant" ? (
        <>
          <MarkdownAnswer
            content={answerDisplay(displayContent, message.status === "streaming", message.sources?.length)}
            relatedImages={message.relatedImages}
          />
          <RelatedImages images={fallbackImages} />
          <CitationList sources={message.sources} onSourceSelect={onSourceSelect} />
          {message.status !== "streaming" && message.status !== "failed" ? <MessageFeedback
            isSaving={Boolean(feedbackState?.isSaving)}
            notice={feedbackState?.notice}
            error={feedbackState?.error}
            onFeedback={onFeedback}
          /> : null}
        </>
      ) : (
        <p>{message.content}</p>
      )}
      {message.requestStage ? <p className="message-state" role="status">{CHAT_STAGES[message.requestStage] || message.requestStage}</p> : null}
      {message.status === "failed" ? (
        <p className="message-state">
          回答生成失败，已保留该问题。
          {message.error ? ` ${message.error}` : ""}
        </p>
      ) : null}
    </article>
  );
}

function MessageFeedback({
  isSaving,
  notice,
  error,
  onFeedback,
}: {
  isSaving: boolean;
  notice?: string;
  error?: string;
  onFeedback: (feedback: MessageFeedbackPayload) => void;
}) {
  const actions: Array<{ label: string; payload: MessageFeedbackPayload }> = [
    { label: "有帮助", payload: { rating: "helpful" } },
    { label: "太简单", payload: { difficulty: "too_easy" } },
    { label: "太难", payload: { difficulty: "too_hard" } },
    { label: "需要例子", payload: { style_feedback: "needs_examples" } },
    { label: "需要推导", payload: { style_feedback: "needs_derivation" } },
    { label: "更简洁", payload: { style_feedback: "more_concise" } },
  ];

  return (
    <div className="message-feedback">
      <div className="message-feedback-actions" aria-label="学习反馈">
        {actions.map((action) => (
          <button
            type="button"
            key={action.label}
            disabled={isSaving}
            onClick={() => onFeedback(action.payload)}
          >
            {action.label}
          </button>
        ))}
      </div>
      {notice ? <p className="message-feedback-note">{notice}</p> : null}
      {error ? <p className="message-feedback-error">{error}</p> : null}
    </div>
  );
}

function getContentWithInlineImages(message: ChatMessage) {
  if (message.role !== "assistant" || !message.relatedImages?.length) {
    return message.content;
  }
  if (extractInlineImageIds(message.content).length > 0) {
    return message.content;
  }

  const referencedImages = pickInlineImages(
    message.relatedImages,
    message.inlineImageRefs,
  );
  if (!referencedImages.length) {
    return message.content;
  }

  return insertImageRefsIntoContent(
    message.content,
    referencedImages.map((image) => image.imageId),
  );
}

function pickInlineImages(
  relatedImages: RelatedImage[],
  inlineImageRefs?: string[],
) {
  const imagesById = new Map(relatedImages.map((image) => [image.imageId, image]));
  const explicitImages =
    inlineImageRefs
      ?.map((imageId) => imagesById.get(imageId))
      .filter((image): image is RelatedImage => Boolean(image)) ?? [];

  return balancedInlineImages(explicitImages.length ? explicitImages : relatedImages);
}

function balancedInlineImages(images: RelatedImage[], maxImages = 3) {
  const selected: RelatedImage[] = [];
  const seenIds = new Set<string>();
  const seenDocuments = new Set<string>();

  for (const image of images) {
    if (seenIds.has(image.imageId) || seenDocuments.has(image.documentId)) continue;
    selected.push(image);
    seenIds.add(image.imageId);
    seenDocuments.add(image.documentId);
    if (selected.length >= maxImages) return selected;
  }

  for (const image of images) {
    if (seenIds.has(image.imageId)) continue;
    selected.push(image);
    seenIds.add(image.imageId);
    if (selected.length >= maxImages) break;
  }

  return selected;
}

function insertImageRefsIntoContent(content: string, imageIds: string[]) {
  if (!imageIds.length || !content.trim()) return content;

  const paragraphs = content.trimEnd().split("\n\n");
  const anchorIndices = paragraphs
    .map((paragraph, index) => ({ paragraph: paragraph.trim(), index }))
    .filter(
      ({ paragraph }) =>
        paragraph &&
        !paragraph.startsWith("```") &&
        !paragraph.startsWith("|") &&
        !paragraph.startsWith("[[image:"),
    )
    .map(({ index }) => index);

  if (!anchorIndices.length) {
    return `${content.trimEnd()}\n\n${imageIds
      .map((imageId) => `[[image:${imageId}]]`)
      .join("\n\n")}`;
  }

  const preferredPositions = [
    anchorIndices[Math.min(1, anchorIndices.length - 1)],
    anchorIndices[Math.floor(anchorIndices.length / 2)],
    anchorIndices[anchorIndices.length - 1],
  ];
  const usedPositions = new Set<number>();
  const insertions = new Map<number, string[]>();

  imageIds.forEach((imageId, index) => {
    let position = preferredPositions[index] ?? anchorIndices[anchorIndices.length - 1];
    if (usedPositions.has(position)) {
      position =
        anchorIndices.find((candidate) => !usedPositions.has(candidate)) ?? position;
    }
    usedPositions.add(position);
    insertions.set(position, [
      ...(insertions.get(position) ?? []),
      `[[image:${imageId}]]`,
    ]);
  });

  const output: string[] = [];
  paragraphs.forEach((paragraph, index) => {
    output.push(paragraph);
    output.push(...(insertions.get(index) ?? []));
  });
  return output.join("\n\n");
}

function getFallbackRelatedImages(message: ChatMessage, content: string) {
  if (!message.relatedImages?.length) return undefined;

  const inlineImageIds = new Set(extractInlineImageIds(content));
  if (inlineImageIds.size === 0) {
    return message.relatedImages;
  }

  const images = message.relatedImages.filter(
    (image) => !inlineImageIds.has(image.imageId),
  );
  return images.length ? images : undefined;
}
