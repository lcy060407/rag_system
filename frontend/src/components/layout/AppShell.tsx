"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";
import { useAuth } from "@/features/auth/AuthProvider";

type AppShellProps = {
  children: ReactNode;
};

type NavLeaf = {
  href: string;
  label: string;
  description: string;
  icon: ReactNode;
};

const CHAT_ICON = (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z" />
  </svg>
);

const DOC_ICON = (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
    <path d="M14 2v6h6" />
    <path d="M9 13h6M9 17h4" />
  </svg>
);

const QA_CHILDREN: NavLeaf[] = [
  { href: "/", label: "对话", description: "知识问答对话", icon: CHAT_ICON },
  { href: "/documents", label: "文档", description: "上传文档、解析知识库、调整问答设置", icon: DOC_ICON },
];

const NAV_ITEMS: NavLeaf[] = [
  {
    href: "/quiz",
    label: "小测验",
    description: "小测验",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M12 20h9" />
        <path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z" />
      </svg>
    ),
  },
  {
    href: "/wrong-book",
    label: "错题",
    description: "错题本",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
        <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
        <path d="M9 7h6M9 11h4" />
      </svg>
    ),
  },
  {
    href: "/profile",
    label: "画像",
    description: "学习画像",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <circle cx="12" cy="8" r="4" />
        <path d="M4 21v-1a7 7 0 0 1 7-7h2a7 7 0 0 1 7 7v1" />
      </svg>
    ),
  },
  {
    href: "/library",
    label: "资料库",
    description: "资料库",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z" />
      </svg>
    ),
  },
];

function isLeafActive(pathname: string, href: string) {
  return href === "/" ? pathname === "/" : pathname.startsWith(href);
}

export function AppShell({ children }: AppShellProps) {
  const pathname = usePathname();
  const { user, logout } = useAuth();
  const qaActive = QA_CHILDREN.some((item) => isLeafActive(pathname, item.href));
  const [qaOpen, setQaOpen] = useState(true);
  const [signingOut, setSigningOut] = useState(false);

  async function signOut() {
    if (signingOut) return;
    setSigningOut(true);
    try {
      await logout();
    } finally {
      setSigningOut(false);
    }
  }

  return (
    <main className="app-shell">
      <aside className="side-rail" aria-label="主导航">
        <div className="side-brand">
          <span className="brand-seal" aria-hidden="true">
            RAG
          </span>
          <div className="brand-block">
            <h1>RAG智慧教学平台</h1>
          </div>
        </div>

        <nav className="app-nav" aria-label="功能导航">
          <div className={`nav-group ${qaActive ? "active" : ""}`}>
            <button
              type="button"
              className="nav-group-toggle"
              aria-expanded={qaOpen}
              onClick={() => setQaOpen((open) => !open)}
              title="问答"
            >
              <span className="nav-icon">{CHAT_ICON}</span>
              <span className="nav-label">问答</span>
              <span className={`nav-chevron ${qaOpen ? "open" : ""}`} aria-hidden="true">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="m6 9 6 6 6-6" />
                </svg>
              </span>
            </button>
            {qaOpen ? (
              <div className="nav-sub">
                {QA_CHILDREN.map((item) => {
                  const isActive = isLeafActive(pathname, item.href);
                  return (
                    <Link
                      key={item.href}
                      href={item.href}
                      className={isActive ? "active" : ""}
                      aria-current={isActive ? "page" : undefined}
                      title={item.description}
                    >
                      <span className="nav-icon">{item.icon}</span>
                      <span className="nav-label">{item.label}</span>
                    </Link>
                  );
                })}
              </div>
            ) : null}
          </div>

          {NAV_ITEMS.map((item) => {
            const isActive = isLeafActive(pathname, item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={isActive ? "active" : ""}
                aria-label={item.label}
                aria-current={isActive ? "page" : undefined}
                title={item.description}
              >
                <span className="nav-icon">{item.icon}</span>
                <span className="nav-label">{item.label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="account-block">
          <div className="account-meta" title={`${user.display_name}（${user.username}）`}>
            <strong>{user.display_name}</strong>
            <span>{user.role === "admin" ? "网站管理员" : "注册用户"}</span>
          </div>
          <button
            type="button"
            className="logout-button"
            onClick={signOut}
            disabled={signingOut}
            aria-label="退出登录"
            title="退出登录"
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M10 17l5-5-5-5M15 12H3" />
              <path d="M14 3h5a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-5" />
            </svg>
            <span>{signingOut ? "正在退出" : "退出登录"}</span>
          </button>
        </div>
      </aside>

      <div className="app-main">{children}</div>
    </main>
  );
}
