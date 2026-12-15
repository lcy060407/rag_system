"use client";

import { useState, type FormEvent } from "react";
import { authApi } from "./api";
import type { AuthResponse } from "@/types/auth";

type AuthMode = "login" | "register";

type AuthScreenProps = {
  onAuthenticated: (response: AuthResponse) => void;
};

export function AuthScreen({ onAuthenticated }: AuthScreenProps) {
  const [mode, setMode] = useState<AuthMode>("login");
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [inviteCode, setInviteCode] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  function switchMode(nextMode: AuthMode) {
    setMode(nextMode);
    setError("");
    setPassword("");
    setInviteCode("");
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;
    setSubmitting(true);
    setError("");
    try {
      const response =
        mode === "login"
          ? await authApi.login({ username: username.trim(), password })
          : await authApi.register({
              username: username.trim(),
              password,
              display_name: displayName.trim(),
              invite_code: inviteCode.trim(),
            });
      onAuthenticated(response);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "操作失败，请稍后重试。");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-intro" aria-label="平台介绍">
        <span className="brand-seal" aria-hidden="true">RAG</span>
        <div>
          <p className="auth-eyebrow">个性化学习空间</p>
          <h1>RAG智慧教学平台</h1>
          <p>
            基于课程文档开展知识问答、小测训练与错题复习。每位用户拥有独立的文档、画像与学习记录。
          </p>
        </div>
        <p className="auth-privacy">登录后仅可访问当前账号的数据。</p>
      </section>

      <section className="auth-panel" aria-label={mode === "login" ? "登录" : "注册"}>
        <div className="auth-tabs" role="tablist" aria-label="账号操作">
          <button
            type="button"
            role="tab"
            aria-selected={mode === "login"}
            className={mode === "login" ? "active" : ""}
            onClick={() => switchMode("login")}
          >
            登录
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "register"}
            className={mode === "register" ? "active" : ""}
            onClick={() => switchMode("register")}
          >
            邀请码注册
          </button>
        </div>

        <div className="auth-heading">
          <h2>{mode === "login" ? "欢迎回来" : "创建学习账号"}</h2>
          <p>
            {mode === "login"
              ? "使用网站账号登录，与服务器系统账号无关。"
              : "请输入管理员提供的邀请码，注册后即可登录。"}
          </p>
        </div>

        <form className="auth-form" onSubmit={submit}>
          <label>
            <span>用户名</span>
            <input
              name="username"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              autoComplete="username"
              pattern="[A-Za-z0-9_\-]{3,32}"
              title="3 至 32 位字母、数字、下划线或连字符"
              required
              autoFocus
            />
          </label>

          {mode === "register" ? (
            <label>
              <span>显示名称</span>
              <input
                name="displayName"
                value={displayName}
                onChange={(event) => setDisplayName(event.target.value)}
                autoComplete="name"
                maxLength={50}
                placeholder="例如：李承烨"
                required
              />
            </label>
          ) : null}

          <label>
            <span>密码</span>
            <input
              name="password"
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete={mode === "login" ? "current-password" : "new-password"}
              minLength={mode === "register" ? 8 : 1}
              maxLength={128}
              placeholder={mode === "register" ? "至少 8 位" : ""}
              required
            />
          </label>

          {mode === "register" ? (
            <label>
              <span>注册邀请码</span>
              <input
                name="inviteCode"
                type="password"
                value={inviteCode}
                onChange={(event) => setInviteCode(event.target.value)}
                autoComplete="off"
                maxLength={200}
                required
              />
            </label>
          ) : null}

          {error ? <p className="auth-error" role="alert">{error}</p> : null}

          <button className="auth-submit" type="submit" disabled={submitting}>
            {submitting
              ? "正在处理…"
              : mode === "login"
                ? "登录并进入平台"
                : "注册并进入平台"}
          </button>
        </form>
      </section>
    </main>
  );
}
