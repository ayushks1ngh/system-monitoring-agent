import { ChatCard } from "@/components/chat-card";

export default function ChatPage() {
  return (
    <div className="p-6 space-y-6">
      <h1 className="text-xl font-semibold">Chat</h1>
      <ChatCard />
    </div>
  );
}
