"use client";

import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/Button";
import type { RAGRetrievalStatus } from "@/types/api";
import type { AnswerLevel, ChatMode, Conversation } from "@/types/chat";

type AskSettingsPanelProps = {
  conversation: Conversation | null;
  ragRetrievalStatus?: RAGRetrievalStatus | null;
  customAgentsMd: string;
  isSavingCustomAgents?: boolean;
  customAgentsError?: string;
  customAgentsNotice?: string;
  onLevelChange: (level: AnswerLevel) => void;
  onChatModeChange: (chatMode: ChatMode) => void;
  onUseProfileChange: (useProfile: boolean) => void;
  onUseMemoryChange: (useMemory: boolean) => void;
  onCustomAgentsChange: (value: string) => void;
  onSaveCustomAgents: () => Promise<void>;
};

const levels: { value: AnswerLevel; label: string }[] = [
  { value: "beginner", label: "入门" },
  { value: "undergraduate", label: "本科" },
  { value: "expert", label: "专家" },
  { value: "custom", label: "自定义" },
];

const retrievalModes: {
  value: ChatMode;
  label: string;
  description: string;
}[] = [
  {
    value: "multimodal",
    label: "多模态精读",
    description: "分析图片、公式和表格，适合精读。",
  },
  {
    value: "fast_text",
    label: "快速文本",
    description: "主要使用文本索引，响应更快。",
  },
];

export function AskSettingsPanel({
  conversation,
  ragRetrievalStatus,
  customAgentsMd,
  isSavingCustomAgents,
  customAgentsError,
  customAgentsNotice,
  onLevelChange,
  onChatModeChange,
  onUseProfileChange,
  onUseMemoryChange,
  onCustomAgentsChange,
  onSaveCustomAgents,
}: AskSettingsPanelProps) {
  const [isCustomPromptOpen, setIsCustomPromptOpen] = useState(false);
  const [isLevelMenuOpen, setIsLevelMenuOpen] = useState(false);
  const levelMenuRef = useRef<HTMLDivElement>(null);
  const customPromptTextareaRef = useRef<HTMLTextAreaElement>(null);
  const level = conversation?.level || "undergraduate";
  const chatMode = conversation?.chatMode || "multimodal";
  const useProfile = conversation?.useProfile ?? true;
  const useMemory = conversation?.useMemory ?? false;
  const personalizationEnabled = useProfile || useMemory;
  const selectedRetrievalMode = retrievalModes.find(
    (item) => item.value === chatMode,
  )!;
  const selectedLevel = levels.find((item) => item.value === level) || levels[1];

  useEffect(() => {
    if (!isLevelMenuOpen) return;

    function closeOnOutsideClick(event: globalThis.MouseEvent) {
      const target = event.target;
      if (!(target instanceof Node)) return;
      if (!levelMenuRef.current?.contains(target)) {
        setIsLevelMenuOpen(false);
      }
    }

    function closeOnEscape(event: globalThis.KeyboardEvent) {
      if (event.key === "Escape") {
        setIsLevelMenuOpen(false);
      }
    }

    document.addEventListener("mousedown", closeOnOutsideClick);
    window.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("mousedown", closeOnOutsideClick);
      window.removeEventListener("keydown", closeOnEscape);
    };
  }, [isLevelMenuOpen]);

  useEffect(() => {
    if (!isCustomPromptOpen) return;
    window.requestAnimationFrame(() => customPromptTextareaRef.current?.focus());

    function closeOnEscape(event: globalThis.KeyboardEvent) {
      if (event.key === "Escape") {
        setIsCustomPromptOpen(false);
      }
    }

    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [isCustomPromptOpen]);

  function selectLevel(nextLevel: AnswerLevel) {
    onLevelChange(nextLevel);
    setIsLevelMenuOpen(false);
    if (nextLevel === "custom") {
      setIsCustomPromptOpen(true);
    }
  }

  return (
    <section className="ask-settings-panel" aria-label="问答设置">
      <div className="panel-heading">
        <div>
          <h2>问答设置</h2>
          <p className="panel-subtitle">
            {conversation
              ? `对当前对话「${conversation.title}」生效。`
              : "请先在「对话」页新建一个对话，设置将保存到该对话。"}
          </p>
        </div>
      </div>

      <div className="chat-control-bar">
        <section className="tool-card answer-depth-control">
          <div className="tool-card-heading">
            <span className="control-label">回答深度</span>
            <span className="depth-current">{selectedLevel.label}</span>
          </div>
          <div className="answer-depth-dropdown" ref={levelMenuRef}>
            <button
              type="button"
              className="answer-depth-button"
              disabled={!conversation}
              aria-haspopup="menu"
              aria-expanded={isLevelMenuOpen}
              onClick={() => setIsLevelMenuOpen((current) => !current)}
            >
              <span>
                <small>当前深度</small>
                <strong>{selectedLevel.label}</strong>
              </span>
              <span className="answer-depth-chevron" aria-hidden="true">
                ∨
              </span>
            </button>
            {isLevelMenuOpen ? (
              <div className="answer-depth-menu" role="menu">
                {levels.map((item) => (
                  <button
                    type="button"
                    key={item.value}
                    className={item.value === level ? "active" : ""}
                    role="menuitemradio"
                    aria-checked={item.value === level}
                    onClick={() => selectLevel(item.value)}
                  >
                    <span>{item.label}</span>
                    {item.value === level ? <strong>已选择</strong> : null}
                  </button>
                ))}
              </div>
            ) : null}
          </div>
          {level === "custom" ? (
            <Button
              type="button"
              variant="secondary"
              className="custom-prompt-open-button"
              disabled={!conversation}
              onClick={() => setIsCustomPromptOpen(true)}
            >
              编辑提示词
            </Button>
          ) : null}
        </section>

        <section className="tool-card mode-selector">
          <div className="tool-card-heading">
            <span className="control-label">检索模式</span>
            <span className="mode-description">{selectedRetrievalMode.description}</span>
          </div>
          <div
            className="segmented-control retrieval-mode-control"
            aria-label="检索模式"
          >
            {retrievalModes.map((item) => (
              <button
                type="button"
                key={item.value}
                className={item.value === chatMode ? "active" : ""}
                disabled={!conversation}
                onClick={() => onChatModeChange(item.value)}
              >
                {item.label}
              </button>
            ))}
          </div>
          <div className="retrieval-runtime">
            <span>{runtimeModeLabel(ragRetrievalStatus?.default_mode)}</span>
            <span>重排{ragRetrievalStatus?.rerank_enabled ? "已启用" : "未启用"}</span>
            {ragRetrievalStatus?.rerank_model ? (
              <span title={ragRetrievalStatus.rerank_provider || undefined}>
                {ragRetrievalStatus.rerank_model}
              </span>
            ) : null}
          </div>
        </section>

        <section className="tool-card personalization-controls">
          <div className="tool-card-heading">
            <span className="control-label">个性化</span>
            <span className="personalization-state">
              {personalizationEnabled ? "画像 + 记忆" : "已关闭"}
            </span>
          </div>
          <div className="personalization-toggle-grid">
            <button
              type="button"
              className={`toggle-pill ${personalizationEnabled ? "active" : ""}`}
              disabled={!conversation}
              aria-pressed={personalizationEnabled}
              onClick={() => {
                const next = !personalizationEnabled;
                onUseProfileChange(next);
                onUseMemoryChange(next);
              }}
            >
              <span className="toggle-indicator" />
              <span>
                <strong>个性化</strong>
                <small>画像 + 记忆</small>
              </span>
            </button>
          </div>
        </section>
      </div>

      {isCustomPromptOpen ? (
        <div
          className="custom-agents-dialog-backdrop"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) {
              setIsCustomPromptOpen(false);
            }
          }}
        >
          <section
            className="custom-agents-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="custom-agents-title"
          >
            <div className="custom-agents-dialog-header">
              <div>
                <h3 id="custom-agents-title">自定义提示词</h3>
              </div>
              <button
                type="button"
                className="dialog-close-button"
                aria-label="关闭自定义提示词窗口"
                onClick={() => setIsCustomPromptOpen(false)}
              >
                ×
              </button>
            </div>
            <p className="custom-agents-dialog-description">
              这段提示词只在回答深度选择“自定义”时生效，用于约束回答难度、讲解风格和输出格式。
            </p>
            <textarea
              ref={customPromptTextareaRef}
              className="custom-agents-dialog-textarea"
              value={customAgentsMd}
              onChange={(event) => onCustomAgentsChange(event.target.value)}
            />
            {customAgentsError ? (
              <p className="error-text">{customAgentsError}</p>
            ) : customAgentsNotice ? (
              <p className="chat-status">{customAgentsNotice}</p>
            ) : null}
            <div className="custom-agents-dialog-actions">
              <Button
                type="button"
                variant="ghost"
                onClick={() => setIsCustomPromptOpen(false)}
              >
                关闭
              </Button>
              <Button
                type="button"
                variant="primary"
                disabled={isSavingCustomAgents}
                onClick={() => void onSaveCustomAgents()}
              >
                {isSavingCustomAgents ? "保存中..." : "保存并用于自定义"}
              </Button>
            </div>
          </section>
        </div>
      ) : null}
    </section>
  );
}

function runtimeModeLabel(mode?: string | null) {
  if (!mode) return "混合检索";
  if (mode === "hybrid") return "混合检索";
  if (mode === "local") return "局部检索";
  if (mode === "global") return "全局检索";
  if (mode === "naive") return "朴素检索";
  return mode;
}
