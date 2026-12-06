"use client";

import { useState, useRef, useEffect } from "react";
import toast from "react-hot-toast";
import { MarkdownViewer } from "@/components/MarkdownViewer";
import { apiFetch, endpoints } from "@/lib/api";
import { useAuthStore } from "@/store/useAuthStore";
import type { ChatMessageItem, FileData } from "@/types";

type Message = {
  id: string;
  sender: "user" | "ai";
  text: string;
};

export function RightPanel({
  sessionId,
  selectedNodeId,
  selectedNodeData,
  activeFileContent,
}: {
  sessionId?: string;
  selectedNodeId?: string | null;
  selectedNodeData?: FileData | null;
  activeFileContent?: string | null;
}) {
  const user = useAuthStore((s) => s.user);
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [isHistoryLoading, setIsHistoryLoading] = useState(false);
  const [isClearing, setIsClearing] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages, isLoading]);

  useEffect(() => {
    if (!sessionId || !user) {
      return;
    }

    let cancelled = false;
    const loadHistory = async () => {
      setIsHistoryLoading(true);
      try {
        const res = await apiFetch(endpoints.projectMessages(sessionId));
        const items: ChatMessageItem[] = res.ok ? await res.json() : [];
        if (cancelled) return;
        setMessages(
          items.map((item) => ({
            id: item.id,
            sender: item.role === "assistant" ? "ai" : "user",
            text: item.content,
          }))
        );
      } catch {
        if (!cancelled) {
          setMessages([]);
        }
      } finally {
        if (!cancelled) {
          setIsHistoryLoading(false);
        }
      }
    };

    void loadHistory();

    return () => {
      cancelled = true;
    };
  }, [sessionId, user]);

  const visibleMessages = sessionId && user ? messages : [];

  const handleClearChat = async () => {
    if (!sessionId || isClearing || isLoading) return;
    setIsClearing(true);
    try {
      const res = await apiFetch(endpoints.projectMessages(sessionId), {
        method: "DELETE",
      });
      if (!res.ok) {
        toast.error("Failed to clear chat history.");
        return;
      }
      setMessages([]);
      toast.success("Chat history cleared.");
    } catch {
      toast.error("Could not clear chat history.");
    } finally {
      setIsClearing(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim() || isLoading || !sessionId) return;

    const userMsg: Message = { id: Date.now().toString(), sender: "user", text: input.trim() };
    setMessages((prev) => [...prev, userMsg]);
    setInput("");
    setIsLoading(true);

    const contextPayload: {
      selectedFile?: {
        id: string;
        path: string;
        imports: string[];
        content: string;
        role: string;
      };
    } = {};
    if (selectedNodeId && selectedNodeData) {
      contextPayload.selectedFile = {
        id: selectedNodeId,
        path: selectedNodeId,
        imports: selectedNodeData.imports,
        content: activeFileContent || selectedNodeData.content || "",
        role: selectedNodeData.role || "File",
      };
    }

    try {
      const response = await apiFetch(endpoints.chat, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          message: userMsg.text,
          session_id: sessionId,
          context: contextPayload,
        }),
      });
      const data = await response.json().catch(() => ({}));

      let replyText = data.reply;
      if (!response.ok) {
        replyText = `Error: ${data.detail || "Server error"}`;
      } else if (!replyText) {
        replyText = "Error: No response from AI.";
      }

      const aiMsg: Message = { id: (Date.now() + 1).toString(), sender: "ai", text: replyText };
      setMessages((prev) => [...prev, aiMsg]);
    } catch (error) {
      console.error("Chat error:", error);
      const errorMsg: Message = {
        id: (Date.now() + 1).toString(),
        sender: "ai",
        text: "Error: Could not connect to chat server.",
      };
      setMessages((prev) => [...prev, errorMsg]);
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="w-full h-full bg-surface-bright flex flex-col overflow-hidden">
      <div className="px-4 py-2.5 border-b border-surface-variant flex items-center justify-between shrink-0 bg-surface">
        <div className="flex items-center gap-2">
          <span className="material-symbols-outlined text-[1rem] text-primary">smart_toy</span>
          <span className="font-ui-label text-xs text-on-surface">DocSwarm AI</span>
        </div>
        {sessionId && visibleMessages.length > 0 && (
          <button
            type="button"
            onClick={() => void handleClearChat()}
            disabled={isClearing || isLoading}
            className="text-xs font-ui-label text-on-surface-variant hover:text-error transition-colors flex items-center gap-1 disabled:opacity-50"
            title="Clear chat history"
          >
            <span className="material-symbols-outlined text-[0.95rem]">delete_sweep</span>
            Clear Chat
          </button>
        )}
      </div>

      <div className="flex-1 overflow-y-auto p-6 flex flex-col">
        {isHistoryLoading ? (
          <div className="flex-1 flex flex-col items-center justify-center text-on-surface-variant">
            <span className="material-symbols-outlined animate-spin text-[2rem] text-primary mb-2">
              progress_activity
            </span>
            <p className="text-xs">Loading conversation...</p>
          </div>
        ) : visibleMessages.length === 0 ? (
          <div className="flex-1 flex flex-col items-center justify-center text-center text-on-surface-variant p-8">
            <span className="material-symbols-outlined text-[3rem] text-outline mb-4">forum</span>
            <h3 className="font-h2 text-h2 text-on-surface mb-2">DocSwarm AI</h3>
            <p className="font-body-md text-[0.8750rem]">
              Ask questions about the uploaded architecture. I can help explain dependencies, module logic, and system structure.
            </p>
          </div>
        ) : (
          <div className="space-y-6 pt-4 pb-4">
            {visibleMessages.map((msg) => (
              <div
                key={msg.id}
                className={`flex gap-3 animate-slide-up-fade ${
                  msg.sender === "user" ? "flex-row-reverse" : ""
                }`}
              >
                {msg.sender === "ai" ? (
                  <div className="w-8 h-8 rounded-full bg-primary-container overflow-hidden flex-shrink-0 flex items-center justify-center text-primary border border-primary-fixed-dim">
                    <span className="material-symbols-outlined text-[1rem]">smart_toy</span>
                  </div>
                ) : (
                  <div className="w-8 h-8 rounded-full bg-surface-container overflow-hidden flex-shrink-0 border border-outline-variant flex items-center justify-center text-on-surface-variant">
                    <span className="material-symbols-outlined text-[1rem]">person</span>
                  </div>
                )}

                <div className={`max-w-[85%] ${msg.sender === "user" ? "text-right" : ""}`}>
                  <div
                    className={`flex items-baseline gap-2 mb-1 ${
                      msg.sender === "user" ? "justify-end" : ""
                    }`}
                  >
                    <span className="font-ui-label text-[0.8125rem] text-on-surface">
                      {msg.sender === "ai" ? "DocSwarm AI" : "You"}
                    </span>
                  </div>
                  <div
                    className={`font-body-md p-3 rounded-lg border inline-block text-left ${
                      msg.sender === "user"
                        ? "bg-[#F1F1EF] border-transparent text-slate-800 rounded-tr-none"
                        : "bg-surface-container-low border-surface-variant text-on-surface-variant rounded-tl-none"
                    }`}
                  >
                    {msg.sender === "ai" ? (
                      <div className="prose-chat">
                        <MarkdownViewer content={msg.text} />
                      </div>
                    ) : (
                      <p className="text-[0.8750rem]">{msg.text}</p>
                    )}
                  </div>
                </div>
              </div>
            ))}
            {isLoading && (
              <div className="flex gap-3 animate-slide-up-fade">
                <div className="w-8 h-8 rounded-full bg-primary-container overflow-hidden flex-shrink-0 flex items-center justify-center text-primary border border-primary-fixed-dim">
                  <span className="material-symbols-outlined text-[1rem]">smart_toy</span>
                </div>
                <div>
                  <div className="flex items-baseline gap-2 mb-1">
                    <span className="font-ui-label text-[0.8125rem] text-on-surface">DocSwarm AI</span>
                  </div>
                  <p className="font-body-md text-[0.8750rem] text-on-surface-variant bg-surface-container-low p-3 rounded-lg rounded-tl-none border border-surface-variant inline-block">
                    <span className="animate-pulse">Thinking...</span>
                  </p>
                </div>
              </div>
            )}
            <div ref={messagesEndRef} />
          </div>
        )}
      </div>

      <div className="p-4 border-t border-surface-variant bg-surface-bright shrink-0">
        <div className="max-w-3xl mx-auto w-full mb-2">
          <span className="text-[0.6875rem] font-ui-label text-on-surface-variant uppercase tracking-wider">
            Current Context:{" "}
            <strong className="text-primary truncate">{selectedNodeId || "Repository Overview"}</strong>
          </span>
        </div>
        <form className="max-w-3xl mx-auto w-full" onSubmit={handleSubmit}>
          <div className="relative flex items-center bg-surface rounded-full border border-outline-variant px-4 py-2 shadow-sm group focus-within:border-primary transition-all">
            <input
              className="flex-1 bg-transparent border-none p-0 font-body-md text-[0.8750rem] text-on-surface placeholder-on-surface-variant focus:ring-0 focus:outline-none"
              placeholder="Ask about this context..."
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={isLoading || isHistoryLoading}
            />
            <button
              type="submit"
              disabled={isLoading || isHistoryLoading || !input.trim()}
              className="flex-shrink-0 w-8 h-8 rounded-full bg-primary text-on-primary flex items-center justify-center hover:bg-on-primary-fixed-variant hover:scale-105 active:scale-95 transition-all shadow-md ml-3 disabled:opacity-50 disabled:hover:bg-primary disabled:hover:scale-100 disabled:active:scale-100"
            >
              <span className="material-symbols-outlined text-[1.1250rem]">arrow_upward</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
