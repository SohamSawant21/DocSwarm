import React from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

function withoutNode<T extends object>(props: T): Omit<T, "node"> {
  const rest = { ...props } as T & { node?: unknown };
  delete rest.node;
  return rest;
}

export function MarkdownViewer({ content }: { content: string }) {
  return (
    <div className="prose prose-slate max-w-none prose-headings:font-display prose-a:text-primary">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          h1: (props) => <h1 className="text-3xl font-bold mt-8 mb-4 border-b pb-2 border-outline-variant" {...withoutNode(props)} />,
          h2: (props) => <h2 className="text-2xl font-semibold mt-6 mb-3" {...withoutNode(props)} />,
          h3: (props) => <h3 className="text-xl font-semibold mt-4 mb-2" {...withoutNode(props)} />,
          p: (props) => <p className="mb-4 text-on-surface leading-relaxed" {...withoutNode(props)} />,
          ul: (props) => <ul className="list-disc pl-6 mb-4 space-y-1" {...withoutNode(props)} />,
          ol: (props) => <ol className="list-decimal pl-6 mb-4 space-y-1" {...withoutNode(props)} />,
          li: (props) => <li className="text-on-surface" {...withoutNode(props)} />,
          pre: (props) => (
            <pre className="bg-[#1e1e1e] text-[#d4d4d4] p-4 rounded-lg overflow-x-auto my-4 text-sm font-mono border border-outline-variant [&>code]:bg-transparent [&>code]:text-inherit [&>code]:p-0 [&>code]:rounded-none" {...withoutNode(props)} />
          ),
          code: ({ className, children, ...props }: React.ComponentPropsWithoutRef<"code"> & { node?: unknown }) => {
            return (
              <code className={`bg-surface-variant text-on-surface px-1.5 py-0.5 rounded text-sm font-mono ${className || ""}`.trim()} {...withoutNode(props)}>
                {children}
              </code>
            );
          },
          blockquote: (props) => <blockquote className="border-l-4 border-primary pl-4 italic text-on-surface-variant my-4 bg-surface-variant/30 py-2 rounded-r-lg" {...withoutNode(props)} />,
          table: (props) => <div className="overflow-x-auto my-6"><table className="w-full text-left border-collapse" {...withoutNode(props)} /></div>,
          th: (props) => <th className="border-b-2 border-outline-variant p-3 font-semibold bg-surface-variant/50" {...withoutNode(props)} />,
          td: (props) => <td className="border-b border-outline-variant p-3" {...withoutNode(props)} />,
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
