import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowUp,
  AtSign,
  Bookmark,
  FileText,
  Image as ImageIcon,
  Radar,
  Search,
} from 'lucide-react';

export interface ToolDef {
  id: string;
  command: string;
  label: string;
  description: string;
  icon: React.ReactNode;
}

/** The tool list behind `@` — Claude Code style, opened downwards. */
export const TOOLS: ToolDef[] = [
  {
    id: 'discover',
    command: '@discover',
    label: 'Discover',
    description: 'Hybrid RAG search across the catalog and the live web',
    icon: <Search size={14} />,
  },
  {
    id: 'generate',
    command: '@generate',
    label: 'Generate image',
    description: 'Generate a concept image from the rest of your prompt',
    icon: <ImageIcon size={14} />,
  },
  {
    id: 'vault',
    command: '@vault',
    label: 'Saved Vault',
    description: 'Open the products you saved 🎁',
    icon: <Bookmark size={14} />,
  },
  {
    id: 'draft',
    command: '@draft',
    label: 'Draft product',
    description: 'Expand an idea into a full product concept',
    icon: <FileText size={14} />,
  },
  {
    id: 'radar',
    command: '@radar',
    label: 'Market radar',
    description: 'Scan App Store demand across storefronts',
    icon: <Radar size={14} />,
  },
];

/** Return the first known `@tool` mentioned in the prompt. */
export function parseTool(text: string): ToolDef | null {
  const match = text.match(/(?:^|\s)@([a-z][\w-]*)/i);
  if (!match) return null;
  const token = `@${match[1].toLowerCase()}`;
  return TOOLS.find((tool) => tool.command === token) ?? null;
}

/** Remove the tool mention from a prompt before it is sent as input. */
export function stripTool(text: string, tool: ToolDef): string {
  const escaped = tool.command.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return text.replace(new RegExp(`(?:^|\\s)${escaped}(?=\\s|$)`, 'i'), ' ').replace(/\s+/g, ' ').trim();
}

interface MentionState {
  start: number;
  query: string;
}

interface ToolComposerProps {
  value: string;
  onChange: (next: string) => void;
  onSubmit: () => void;
  controls?: React.ReactNode;
  busy?: boolean;
  hero?: boolean;
}

export const ToolComposer: React.FC<ToolComposerProps> = ({
  value,
  onChange,
  onSubmit,
  controls,
  busy = false,
  hero = false,
}) => {
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const [mention, setMention] = useState<MentionState | null>(null);
  const [activeIndex, setActiveIndex] = useState(0);

  const filtered = useMemo(() => {
    const q = (mention?.query ?? '').toLowerCase();
    if (!q) return TOOLS;
    return TOOLS.filter(
      (tool) =>
        tool.command.slice(1).toLowerCase().startsWith(q) ||
        tool.label.toLowerCase().includes(q),
    );
  }, [mention]);

  useEffect(() => {
    setActiveIndex(0);
  }, [mention?.query]);

  const readMention = (text: string, caret: number): MentionState | null => {
    const before = text.slice(0, caret);
    const at = before.lastIndexOf('@');
    if (at === -1) return null;
    if (at > 0 && !/\s/.test(before.charAt(at - 1))) return null;
    const query = before.slice(at + 1);
    if (/\s/.test(query)) return null;
    return { start: at, query };
  };

  const handleChange = (event: React.ChangeEvent<HTMLTextAreaElement>) => {
    const text = event.target.value;
    onChange(text);
    setMention(readMention(text, event.target.selectionStart ?? text.length));
  };

  const insertTool = (tool: ToolDef) => {
    if (!mention) return;
    const tokenEnd = mention.start + 1 + mention.query.length;
    const before = value.slice(0, mention.start);
    const after = value.slice(tokenEnd);
    const next = `${before}${tool.command} ${after}`;
    onChange(next);
    setMention(null);
    const caret = mention.start + tool.command.length + 1;
    requestAnimationFrame(() => {
      const el = textareaRef.current;
      if (!el) return;
      el.focus();
      el.setSelectionRange(caret, caret);
    });
  };

  const openTools = () => {
    const el = textareaRef.current;
    const caret = el?.selectionStart ?? value.length;
    const before = value.slice(0, caret);
    const spacer = before && !/\s$/.test(before) ? ' ' : '';
    const start = caret + spacer.length;
    onChange(`${before}${spacer}@${value.slice(caret)}`);
    setMention({ start, query: '' });
    requestAnimationFrame(() => {
      if (!el) return;
      el.focus();
      const pos = start + 1;
      el.setSelectionRange(pos, pos);
    });
  };

  const handleKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (mention && filtered.length > 0) {
      if (event.key === 'ArrowDown') {
        event.preventDefault();
        setActiveIndex((index) => (index + 1) % filtered.length);
        return;
      }
      if (event.key === 'ArrowUp') {
        event.preventDefault();
        setActiveIndex((index) => (index - 1 + filtered.length) % filtered.length);
        return;
      }
      if (event.key === 'Enter' || event.key === 'Tab') {
        event.preventDefault();
        insertTool(filtered[activeIndex]);
        return;
      }
    }
    if (event.key === 'Escape' && mention) {
      event.preventDefault();
      setMention(null);
      return;
    }
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      setMention(null);
      onSubmit();
    }
  };

  return (
    <form
      className="claude-composer composer-shell"
      onSubmit={(event) => {
        event.preventDefault();
        setMention(null);
        onSubmit();
      }}
    >
      <textarea
        ref={textareaRef}
        id="studioPrompt"
        className="claude-composer-input"
        rows={hero ? 3 : 2}
        placeholder="Describe what you need… type @ to load the tool list"
        value={value}
        onChange={handleChange}
        onKeyDown={handleKeyDown}
        onBlur={() => {
          window.setTimeout(() => setMention(null), 120);
        }}
        autoFocus={hero}
        aria-expanded={Boolean(mention)}
        aria-controls="tool-menu"
        aria-autocomplete="list"
      />

      {mention && (
        <div className="tool-menu" id="tool-menu" role="listbox" aria-label="Tools">
          <div className="tool-menu-head">
            <span className="tool-menu-title">Tools</span>
            <span className="tool-menu-hint">↑↓ navigate · ↵ insert</span>
          </div>

          {filtered.length === 0 ? (
            <div className="tool-menu-empty">
              No tool matches <span className="mono">@{mention.query}</span>
            </div>
          ) : (
            filtered.map((tool, index) => (
              <button
                key={tool.id}
                type="button"
                role="option"
                aria-selected={index === activeIndex}
                className={`tool-menu-item ${index === activeIndex ? 'active' : ''}`}
                onMouseEnter={() => setActiveIndex(index)}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => insertTool(tool)}
              >
                <span className="tool-menu-icon">{tool.icon}</span>
                <span className="tool-menu-label">{tool.label}</span>
                <span className="tool-menu-cmd">{tool.command}</span>
                <span className="tool-menu-desc">{tool.description}</span>
              </button>
            ))
          )}

          <div className="tool-menu-foot">
            <span>esc</span> close · approval is asked before any tool runs
          </div>
        </div>
      )}

      <div className="claude-composer-bar">
        <div className="row-wrap" style={{ gap: 6 }}>
          <button
            type="button"
            className={`claude-pill-control ${mention ? 'active' : ''}`}
            onClick={openTools}
            title="Load the tool list (@)"
          >
            <AtSign size={13} /> Tools
          </button>
          {controls}
        </div>

        <button
          type="submit"
          className="claude-send-btn"
          disabled={!value.trim() || busy}
          aria-label="Send prompt"
          title="Send (Enter)"
        >
          <ArrowUp size={17} />
        </button>
      </div>
    </form>
  );
};
