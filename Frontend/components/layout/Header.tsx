"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import { SettingsMenu } from "./SettingsMenu";
import { ThemeToggle } from "./ThemeToggle";

const NAV = [
  { href: "/", label: "Feed" },
  { href: "/trends", label: "Trends" },
  { href: "/ideas", label: "Ideas" },
  { href: "/sources", label: "Sources" },
];

export function Header() {
  const pathname = usePathname();
  const router = useRouter();
  const [query, setQuery] = useState("");

  function submitSearch(e: React.FormEvent) {
    e.preventDefault();
    const q = query.trim();
    if (q.length >= 2) router.push(`/search?q=${encodeURIComponent(q)}`);
  }

  return (
    <header className="sticky top-0 z-20 border-b-2 border-black dark:border-white bg-white/95 dark:bg-neutral-950/95 backdrop-blur-md">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-8 gap-y-2 px-4 py-3">
        <Link href="/" className="flex items-baseline gap-2">
          <span className="font-display text-3xl font-bold italic tracking-tight text-black dark:text-white">
            TheNewLayer
          </span>
          <span className="hidden text-[11px] font-medium uppercase tracking-[0.2em] text-neutral-400 dark:text-neutral-500 sm:inline">
            tech intelligence
          </span>
        </Link>

        <nav className="flex gap-6 text-sm font-semibold uppercase tracking-wider">
          {NAV.map(({ href, label }) => {
            const active =
              href === "/" ? pathname === "/" : pathname.startsWith(href);
            return (
              <Link
                key={href}
                href={href}
                className={`relative py-1.5 transition-colors ${
                  active ? "text-black dark:text-white" : "text-neutral-400 dark:text-neutral-500 hover:text-black dark:hover:text-white"
                }`}
              >
                {label}
                {active && (
                  <span className="absolute inset-x-0 -bottom-[15px] h-0.5 bg-black dark:bg-white" />
                )}
              </Link>
            );
          })}
        </nav>

        <div className="ml-auto flex min-w-45 flex-1 items-center gap-3 sm:max-w-sm">
          <form onSubmit={submitSearch} className="flex-1">
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search everything…"
              className="w-full rounded-full border border-neutral-300 dark:border-neutral-700 bg-neutral-50 dark:bg-neutral-900 px-4 py-2 text-sm placeholder:text-neutral-400 focus:border-black dark:focus:border-white focus:bg-white dark:focus:bg-neutral-900 focus:outline-none"
            />
          </form>
          <ThemeToggle />
          <SettingsMenu />
        </div>
      </div>
    </header>
  );
}
