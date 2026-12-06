import type { Config } from 'tailwindcss';

const config: Config = {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        canvas: 'var(--canvas)',
        panel: 'var(--panel)',
        line: 'var(--line)',
        ink: 'var(--ink)',
        'ink-muted': 'var(--ink-muted)',
        accent: 'var(--accent)',
        'sev-critical': 'var(--sev-critical)',
        'sev-high': 'var(--sev-high)',
        'sev-high-ink': 'var(--sev-high-ink)',
        'sev-medium': 'var(--sev-medium)',
        'sev-medium-ink': 'var(--sev-medium-ink)',
        'sev-low': 'var(--sev-low)',
        unknown: 'var(--unknown)',
      },
      fontFamily: {
        sans: ['"IBM Plex Sans"', 'system-ui', '-apple-system', 'sans-serif'],
        mono: ['"IBM Plex Mono"', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      fontSize: {
        '2xs': ['12px', { lineHeight: '16px' }],
        xs: ['12px', { lineHeight: '16px' }],
        sm: ['13px', { lineHeight: '18px' }],
        base: ['14px', { lineHeight: '20px' }],
        md: ['16px', { lineHeight: '24px' }],
        lg: ['20px', { lineHeight: '28px' }],
        xl: ['24px', { lineHeight: '32px' }],
      },
      borderRadius: {
        DEFAULT: '4px',
        sm: '2px',
        md: '4px',
      },
      boxShadow: {
        none: 'none',
        floating: '0 4px 14px rgba(23, 32, 43, 0.10)',
      },
    },
  },
  plugins: [],
};

export default config;
