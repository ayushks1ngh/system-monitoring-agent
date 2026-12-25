"use client";

import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { api } from "@/lib/api";
import { usePoll } from "@/hooks/use-poll";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Markdown } from "@/components/markdown";

type Message = { role: "user" | "agent" | "error"; text: string };

const EXAMPLES = ["What needs attention right now?", "Which pods are restarting, and why?", "Search the logs for errors in the last hour"];

export function ChatCard() {
  // A link can fill in a question but never sends it: the person decides.
  const [input, setInput] = useState(useSearchParams().get("ask") ?? "");
  const [messages, setMessages] = useState<Message[]>([]);
  const [loading, setLoading] = useState(false);
  const { data: health } = usePoll(api.health);
  const end = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (messages.length) end.current?.scrollIntoView({ block: "nearest" });
  }, [messages, loading]);

  async function send(text: string) {
    const query = text.trim();
    if (!query || loading) return;
    setInput("");
    setMessages((m) => [...m, { role: "user", text: query }]);
    setLoading(true);
    let reply: Message;
    try {
      const data = await api.chat(query);
      reply = { role: "agent", text: data.response || "The assistant returned an empty reply. Try rephrasing the question." };
    } catch (e) {
      reply = { role: "error", text: e instanceof Error ? e.message : "The request failed. Try again." };
      setInput(query);
    }
    setMessages((m) => [...m, reply]);
    setLoading(false);
    field.current?.focus();
  }

  return (
    <div className="space-y-4">
      {health?.ai_enabled === false && (
        <p role="status" className="rounded-lg border border-warning/50 p-3 text-sm">
          The assistant is off because no AI model is connected. Set <code className="font-mono">MODEL_PROVIDER</code>,{" "}
          <code className="font-mono">MODEL_ID</code> and the provider&apos;s credentials on the region plane, then restart it.
          Monitoring and alerts keep working.
        </p>
      )}
      <div
        role="log"
        aria-label="Conversation"
        tabIndex={0}
        className="h-[55dvh] min-h-48 space-y-3 overflow-y-auto rounded-xl border bg-card p-4 outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        {messages.length === 0 && !loading && (
          <div className="space-y-3 text-sm">
            <p className="text-muted-foreground">Ask about your infrastructure, for example:</p>
            <ul className="space-y-2">
              {EXAMPLES.map((q) => (
                <li key={q}>
                  <Button variant="outline" className="h-auto py-1.5 text-left whitespace-normal" onClick={() => { setInput(q); field.current?.focus(); }}>
                    {q}
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {messages.map((m, i) => (
          <div
            key={i}
            className={cn(
              "w-fit max-w-[90%] rounded-lg px-3 py-2 text-sm break-words",
              m.role === "user" && "ml-auto bg-primary whitespace-pre-wrap text-primary-foreground",
              m.role === "agent" && "bg-muted",
              m.role === "error" && "border border-destructive/50"
            )}
          >
            <span className="sr-only">{m.role === "user" ? "You: " : "Assistant: "}</span>
            {m.role === "agent" ? <Markdown>{m.text}</Markdown> : m.role === "error" ? `Not answered: ${m.text}` : m.text}
          </div>
        ))}
        {loading && <p className="text-sm text-muted-foreground">Investigating… this can take a minute.</p>}
        <div ref={end} />
      </div>
      <form
        className="flex items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          send(input);
        }}
      >
        <label className="flex-1 space-y-1 text-sm">
          <span>Your question</span>
          <Textarea
            ref={field}
            rows={2}
            className="max-h-40 min-h-0"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                send(input);
              }
            }}
          />
        </label>
        <Button type="submit" disabled={loading || !input.trim()}>
          Send
        </Button>
      </form>
    </div>
  );
}
