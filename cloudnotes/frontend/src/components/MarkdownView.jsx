import { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import rehypeHighlight from "rehype-highlight";
import "katex/dist/katex.min.css";
import "highlight.js/styles/github.css";

function extractText(node) {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(extractText).join("");
  if (node && typeof node === "object" && node.props?.children !== undefined) {
    return extractText(node.props.children);
  }
  return "";
}

function CodeBlockPre({ children, ...props }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    const codeText = extractText(children).replace(/\n$/, "");
    if (!codeText) return;
    try {
      await navigator.clipboard.writeText(codeText);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API unavailable in restricted contexts
    }
  };

  return (
    <div className="relative group my-3">
      <button
        type="button"
        onClick={handleCopy}
        aria-label="Copy code"
        className="absolute right-2.5 top-2.5 z-10 px-2 py-1 rounded-lg bg-white/90 hover:bg-white border border-line text-[10px] font-semibold text-ink shadow-2xs opacity-90 sm:opacity-0 sm:group-hover:opacity-100 focus:opacity-100 transition cursor-pointer"
      >
        {copied ? "Copied!" : "Copy"}
      </button>
      <pre {...props}>{children}</pre>
    </div>
  );
}

export default function MarkdownView({ children }) {
  return (
    <div className="md-preview">
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[rehypeKatex, rehypeHighlight]}
        components={{
          pre: CodeBlockPre,
          a: ({ href, children: linkChildren, ...props }) => (
            <a href={href} target="_blank" rel="noopener noreferrer" {...props}>
              {linkChildren}
            </a>
          ),
        }}
      >
        {children?.trim() ? children : "*Nothing to preview yet.*"}
      </ReactMarkdown>
    </div>
  );
}
