"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const sections = [
  { href: "/profile", label: "学习偏好" },
  { href: "/profile/memory", label: "审核候选记忆" },
];

export function ProfileNavigation() {
  const pathname = usePathname();

  return (
    <nav className="profile-section-nav" aria-label="画像与记忆">
      {sections.map(({ href, label }) => (
        <Link key={href} href={href} aria-current={pathname === href ? "page" : undefined}>
          <span>{label}</span>
          <span aria-hidden="true">↗</span>
        </Link>
      ))}
    </nav>
  );
}
