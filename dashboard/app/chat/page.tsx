import { Suspense } from "react";
import { ChatCard } from "@/components/chat-card";
import { Page } from "@/components/page";

export default function ChatPage() {
  return (
    <Page title="Chat" description="Ask questions about your systems. Risky changes still need approval.">
      <Suspense>
        <ChatCard />
      </Suspense>
    </Page>
  );
}
