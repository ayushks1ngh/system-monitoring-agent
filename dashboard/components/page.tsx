import { CircleAlert } from "lucide-react";

export function Page({ title, description, children }: { title: string; description: string; children: React.ReactNode }) {
  return (
    <div className="mx-auto max-w-6xl space-y-6 p-4 sm:p-6">
      <header className="space-y-1">
        <h1 className="text-xl font-semibold text-balance">{title}</h1>
        <p className="text-sm text-muted-foreground">{description}</p>
      </header>
      {children}
    </div>
  );
}

/** Shown above the last known data, so a failed refresh never hides it. */
export function LoadError({ error, retry }: { error: string; retry: () => void }) {
  if (!error) return null;
  return (
    <div role="alert" className="flex flex-wrap items-center gap-2 rounded-lg border border-destructive/40 p-3 text-sm">
      <CircleAlert className="size-4 shrink-0 text-destructive" aria-hidden />
      <span>Could not load the latest data: {error}</span>
      <button type="button" onClick={retry} className="font-medium text-primary underline underline-offset-4">
        Try again
      </button>
    </div>
  );
}
