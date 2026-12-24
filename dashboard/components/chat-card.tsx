"use client";

import { useState, useRef, useEffect } from "react";
import { api } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";

type Message = { role: "user" | "agent"; text: string };

export function ChatCard() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    scrollRef.current?.scrollTo(0, scrollRef.current.scrollHeight);
  }, [messages]);

  async function send() {
    const q = input.trim();
    if (!q || loading) return;
    setInput("");
    setMessages((m) => [...m, { role: "user", text: q }]);
    setLoading(true);
    try {
      const data = await api.chat(q);
      setMessages((m) => [...m, { role: "agent", text: data.response || data.error || "No response" }]);
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : "Unknown error";
      setMessages((m) => [...m, { role: "agent", text: `Error: ${msg}` }]);
    }
    setLoading(false);
  }

  return (
    <Card className="col-span-full">
      <CardHeader className="pb-3">
        <CardTitle className="text-base">Chat</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <ScrollArea className="h-[300px] rounded-md border p-3" ref={scrollRef}>
          {messages.length === 0 && (
            <p className="text-sm text-muted-foreground">Ask about your infrastructure...</p>
          )}
          {messages.map((m, i) => (
            <div
              key={i}
              className={`mb-2 rounded-md p-2 text-sm ${
                m.role === "user" ? "bg-primary/10 text-right" : "bg-muted"
              }`}
            >
              <span className="whitespace-pre-wrap">{m.text}</span>
            </div>
          ))}
          {loading && <div className="text-sm text-muted-foreground animate-pulse">Thinking...</div>}
        </ScrollArea>
        <div className="flex gap-2">
          <Input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && send()}
            placeholder="What's the health across all regions?"
            disabled={loading}
          />
          <Button onClick={send} disabled={loading}>
            Send
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
