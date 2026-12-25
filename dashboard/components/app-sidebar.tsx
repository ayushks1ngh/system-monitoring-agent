"use client";

import { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTheme } from "next-themes";
import { Activity, CircleCheck, LayoutDashboard, Menu, MessageSquare, ScrollText, Settings, SunMoon, TriangleAlert } from "lucide-react";
import { api } from "@/lib/api";
import { usePoll } from "@/hooks/use-poll";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from "@/components/ui/sheet";

const NAV = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/incidents", label: "Incidents", icon: TriangleAlert },
  { href: "/approvals", label: "Approvals", icon: CircleCheck },
  { href: "/chat", label: "Chat", icon: MessageSquare },
  { href: "/audit", label: "Audit log", icon: ScrollText },
  { href: "/config", label: "Configuration", icon: Settings },
];

function Brand() {
  return (
    <span className="flex items-center gap-2 text-sm font-semibold">
      <Activity className="size-5 text-primary" aria-hidden />
      System Monitoring
    </span>
  );
}

function Nav({ counts, onNavigate }: { counts: Record<string, number>; onNavigate?: () => void }) {
  const pathname = usePathname();
  const { resolvedTheme, setTheme } = useTheme();
  return (
    <>
      <nav aria-label="Main" className="flex-1 space-y-1 p-2">
        {NAV.map(({ href, label, icon: Icon }) => {
          const active = pathname === href;
          return (
            <Link
              key={href}
              href={href}
              onClick={onNavigate}
              aria-current={active ? "page" : undefined}
              className={cn(
                "flex items-center gap-3 rounded-md px-3 py-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring",
                active ? "bg-muted font-medium text-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground"
              )}
            >
              <Icon className={cn("size-4", active && "text-primary")} aria-hidden />
              {label}
              {counts[href] > 0 && (
                <span className="ml-auto rounded-full bg-primary px-1.5 text-xs font-medium text-primary-foreground tabular-nums">
                  {counts[href]}
                  <span className="sr-only"> open</span>
                </span>
              )}
            </Link>
          );
        })}
      </nav>
      <div className="border-t p-2">
        <Button
          variant="ghost"
          className="w-full justify-start gap-3 px-3 text-muted-foreground"
          onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
        >
          <SunMoon aria-hidden />
          Switch theme
        </Button>
      </div>
    </>
  );
}

export function AppSidebar() {
  const [open, setOpen] = useState(false);
  const health = usePoll(api.health);
  const approvals = usePoll(api.approvals);
  const counts = {
    "/incidents": health.data?.active_incidents ?? 0,
    "/approvals": approvals.data?.approvals.length ?? 0,
  };

  return (
    <>
      <aside className="hidden w-56 shrink-0 flex-col border-r bg-card md:flex">
        <div className="border-b p-4">
          <Brand />
        </div>
        <Nav counts={counts} />
      </aside>
      <div className="flex items-center justify-between border-b bg-card px-4 py-2 md:hidden">
        <Brand />
        <Sheet open={open} onOpenChange={setOpen}>
          <SheetTrigger asChild>
            <Button variant="ghost" size="icon" className="size-10">
              <Menu aria-hidden />
              <span className="sr-only">Open menu</span>
            </Button>
          </SheetTrigger>
          <SheetContent side="left" className="gap-0">
            <SheetTitle className="border-b p-4">
              <Brand />
            </SheetTitle>
            <SheetDescription className="sr-only">Main menu</SheetDescription>
            <Nav counts={counts} onNavigate={() => setOpen(false)} />
          </SheetContent>
        </Sheet>
      </div>
    </>
  );
}
