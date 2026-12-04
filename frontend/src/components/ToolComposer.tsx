import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowUp,
  AtSign,
  Bookmark,
  FileText,
  Radar,
  Search,
  UserRound,
} from 'lucide-react';

export interface ToolDef {
  id: string;
  command: string;
  label: string;
  description: string;
  icon: React.ReactNode;
  aliases?: string[];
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
    id: 'customer',
    command: '@customer',
    label: 'Serve your customer',
    description: 'Research a customer-profile artifact from the web',
    icon: <UserRound size={14} />,
    aliases: ['@serve', '@customer-profile'],
  },
  {
    id: 'radar',
    command: '@radar',
    label: 'Market radar',
    description: 'Scan App Store demand, then chain into @draft and @vault',
    icon: <Radar size={14} />,
  },
  {
    id: 'draft',
    command: '@draft',
    label: 'Draft product',
    description: 'Expand the approved brief into a full product concept',
    icon: <FileText size={14} />,
  },
  {
    id: 'vault',
    command: '@vault',
    label: 'Saved Vault',
    description: 'Save the approved draft into Saved Vault 🎁',
    icon: <Bookmark size={14} />,
    aliases: ['@saved'],
  },
];

const MENTION = /(?:^|\s)@([a-z][\w-]*)/gi;

/** Every known `@tool` in the prompt, in the order the user wrote them. */
export function parseTools(text: string): ToolDef[] {
  const found: ToolDef[] = [];
  for (const match of text.matchAll(MENTION)) {
    const token = `@${match[1].toLowerCase()}`;
    const tool = TOOLS.find(
      (item) => item.command === token || item.aliases?.includes(token),
    );
    if (tool && !found.some((item) => item.id === tool.id)) found.push(tool);
  }
  return found;
}

/** Return the first known `@tool` mentioned in the prompt. */
export function parseTool(text: string): ToolDef | null {
  return parseTools(text)[0] ?? null;
}

/** Remove one tool mention (including aliases) from a prompt. */
export function stripTool(text: string, tool: ToolDef): string {
  let next = text;
  for (const command of [tool.command, ...(tool.aliases ?? [])]) {
    const escaped = command.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    next = next.replace(new RegExp(`(?:^|\\s)${escaped}(?=\\s|$)`, 'gi'), ' ');
  }
  return next.replace(/\s+/g, ' ').trim();
}

/** Remove every known tool mention before the prompt becomes tool input. */
export function stripTools(text: string): string {
  return TOOLS.reduce((current, tool) => stripTool(current, tool), text);
}

/** "I want to create a digital product" is a chain request, not a search. */
export function isProductChainIntent(text: string): boolean {
  return /\b(create|build|launch|make|ship|start)\b[\s\S]{0,48}\b(digital\s+)?product\b|\bproduct\s+(idea|concept)\b/i.test(
    text,
  );
}

/** "Make a customer profile" opens the Serve Your Customers artifact. */
export function isCustomerIntent(text: string): boolean {
  return /\b(customer|client|buyer|persona)\s+(profile|persona|avatar|icp)\b|\bserve\s+(a|my|our|the)\s+customer\b|\bprofile\s+(a|my|our|the)\s+(customer|client|buyer)\b/i.test(
    text,
  );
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
            <span>esc</span> close · nothing is saved or sent before you approve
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
