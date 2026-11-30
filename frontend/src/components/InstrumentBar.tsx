import React from 'react';
import { NavLink } from 'react-router-dom';

const ROMAN = ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X'];

interface NavEntry {
  to: string;
  label: string;
  end?: boolean;
}

const LINKS: NavEntry[] = [
  { to: '/',          label: 'Studio',     end: true },
  { to: '/vault',     label: 'Vault' },
  { to: '/history',   label: 'History' },
  { to: '/radar',     label: 'Radar' },
  { to: '/appstore',  label: 'App Store' },
  { to: '/create',    label: 'Create' },
  { to: '/evaluate',  label: 'Benchmark' },
  { to: '/audit',     label: 'Audit' },
  { to: '/lab',       label: 'Lab' },
];

export const InstrumentBar: React.FC = () => (
  <nav className="instrument-bar" aria-label="Primary Navigation">
    <div className="instrument-top">
      <NavLink to="/" end className="instrument-brand">
        <div className="brand-monogram">A</div>
        <div>
          <div className="brand-title">Agentic Recommender</div>
          <div className="brand-subtitle">Verified Digital Product Discovery</div>
        </div>
      </NavLink>
    </div>

    <div className="nav-links">
      {LINKS.map((link, index) => (
        <NavLink
          key={link.to}
          to={link.to}
          end={link.end}
          className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}
        >
          <span className="nav-num" aria-hidden="true">
            {ROMAN[index] ?? index + 1}.
          </span>
          {link.label}
        </NavLink>
      ))}
    </div>
  </nav>
);
