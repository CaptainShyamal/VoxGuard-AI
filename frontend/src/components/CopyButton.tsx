import { useState } from 'react';
import { Check, Copy } from 'lucide-react';

export function CopyButton({ value, label = 'Copy identifier' }: { value: string; label?: string }): JSX.Element {
  const [copied, setCopied] = useState(false);

  const handleCopy = async (e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 1400);
    } catch {
      // Clipboard may be unavailable in non-HTTPS test envs
    }
  };

  return (
    <button
      type="button"
      onClick={handleCopy}
      title={copied ? 'Copied' : label}
      aria-label={copied ? 'Copied' : label}
      className="inline-flex h-5 w-5 items-center justify-center rounded border border-transparent text-ink-muted transition-colors duration-100 hover:border-line hover:bg-canvas hover:text-ink"
    >
      {copied ? (
        <Check className="h-3 w-3 text-sev-low" strokeWidth={1.75} />
      ) : (
        <Copy className="h-3 w-3" strokeWidth={1.5} />
      )}
    </button>
  );
}
