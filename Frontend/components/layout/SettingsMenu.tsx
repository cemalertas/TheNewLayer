"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { getAppSettings, updateAppSettings } from "@/lib/api";

const PROVIDERS = [
  { value: "auto", label: "Auto (first with a key)" },
  { value: "groq", label: "Groq" },
  { value: "anthropic", label: "Claude (Anthropic)" },
  { value: "openai", label: "OpenAI" },
];

const MODEL_FIELDS = [
  { key: "groq_model", label: "Groq model (trends/ideas)" },
  { key: "groq_fast_model", label: "Groq fast model (classification)" },
  { key: "anthropic_model", label: "Claude model" },
  { key: "openai_model", label: "OpenAI model" },
] as const;

export function SettingsMenu() {
  const [open, setOpen] = useState(false);
  const panelRef = useRef<HTMLDivElement>(null);
  const queryClient = useQueryClient();

  const settings = useQuery({
    queryKey: ["app-settings"],
    queryFn: getAppSettings,
    enabled: open,
  });

  const [form, setForm] = useState<Record<string, string>>({});
  useEffect(() => {
    if (settings.data) {
      setForm({
        llm_provider: settings.data.llm_provider,
        groq_model: settings.data.groq_model,
        groq_fast_model: settings.data.groq_fast_model,
        anthropic_model: settings.data.anthropic_model,
        openai_model: settings.data.openai_model,
      });
    }
  }, [settings.data]);

  const save = useMutation({
    mutationFn: () => updateAppSettings(form),
    onSuccess: (updated) => {
      queryClient.setQueryData(["app-settings"], updated);
    },
  });

  // Close when clicking outside
  useEffect(() => {
    if (!open) return;
    function onClick(e: MouseEvent) {
      if (panelRef.current && !panelRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, [open]);

  const keys = settings.data?.providers_with_keys ?? {};

  return (
    <div className="relative" ref={panelRef}>
      <button
        onClick={() => setOpen(!open)}
        title="App settings — LLM provider & models"
        aria-label="App settings"
        className="flex size-9 items-center justify-center rounded-full border border-neutral-300 dark:border-neutral-700 text-lg transition-colors hover:border-black dark:hover:border-white"
      >
        ⚙
      </button>

      {open && (
        <div className="absolute right-0 top-11 z-30 w-80 rounded-md border-2 border-black dark:border-white bg-white dark:bg-neutral-950 p-4 shadow-xl">
          <h2 className="text-xs font-bold uppercase tracking-[0.2em] text-neutral-500 dark:text-neutral-400">
            AI settings
          </h2>

          {settings.isPending && (
            <p className="mt-3 text-sm text-neutral-500 dark:text-neutral-400">Loading…</p>
          )}
          {settings.isError && (
            <p className="mt-3 text-sm text-rose-600 dark:text-rose-400">
              Couldn’t load settings — is the backend running?
            </p>
          )}

          {settings.data && (
            <>
              <label className="mt-3 block text-sm font-medium text-neutral-700 dark:text-neutral-300">
                Provider
                <select
                  value={form.llm_provider ?? "auto"}
                  onChange={(e) =>
                    setForm({ ...form, llm_provider: e.target.value })
                  }
                  className="mt-1 w-full rounded-md border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-900 px-3 py-2 text-sm focus:border-black dark:focus:border-white focus:outline-none"
                >
                  {PROVIDERS.map(({ value, label }) => {
                    const missingKey = value !== "auto" && !keys[value];
                    return (
                      <option key={value} value={value}>
                        {label}
                        {missingKey ? " — no API key in .env" : ""}
                      </option>
                    );
                  })}
                </select>
              </label>
              {form.llm_provider !== "auto" &&
                form.llm_provider &&
                !keys[form.llm_provider] && (
                  <p className="mt-1 text-xs text-amber-700 dark:text-amber-400">
                    No {form.llm_provider} key in .env — AI features will be
                    unavailable until you add one and restart.
                  </p>
                )}

              {MODEL_FIELDS.map(({ key, label }) => (
                <label
                  key={key}
                  className="mt-3 block text-sm font-medium text-neutral-700 dark:text-neutral-300"
                >
                  {label}
                  <input
                    value={form[key] ?? ""}
                    onChange={(e) => setForm({ ...form, [key]: e.target.value })}
                    placeholder={settings.data.defaults[key]}
                    className="mt-1 w-full rounded-md border border-neutral-300 dark:border-neutral-700 bg-white dark:bg-neutral-900 px-3 py-2 text-sm placeholder:text-neutral-400 focus:border-black dark:focus:border-white focus:outline-none"
                  />
                </label>
              ))}

              <div className="mt-4 flex items-center gap-2">
                <button
                  onClick={() => save.mutate()}
                  disabled={save.isPending}
                  className="rounded-full bg-black dark:bg-white px-4 py-1.5 text-sm font-medium text-white dark:text-black transition-colors hover:bg-neutral-700 dark:hover:bg-neutral-300 disabled:opacity-40"
                >
                  {save.isPending ? "Saving…" : "Save"}
                </button>
                {save.isSuccess && (
                  <span className="text-xs text-emerald-700 dark:text-emerald-400">
                    Applied — workers pick it up within seconds.
                  </span>
                )}
                {save.isError && (
                  <span className="text-xs text-rose-600 dark:text-rose-400">Save failed.</span>
                )}
              </div>

              <p className="mt-3 text-xs leading-relaxed text-neutral-500 dark:text-neutral-400">
                API keys stay in <code>.env</code> and can’t be changed here.
                Clearing a field resets it to the default.
              </p>
            </>
          )}
        </div>
      )}
    </div>
  );
}
