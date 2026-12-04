import React, { useId } from 'react';

interface ShinyHeartProps {
  size?: number;
  title?: string;
}

/** A glossy heart with a filled pink gradient and a highlight, used as an emoji. */
export const ShinyHeart: React.FC<ShinyHeartProps> = ({ size = 18, title = 'Shiny heart' }) => {
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, '');
  const fillId = `heart-fill-${uid}`;
  const glossId = `heart-gloss-${uid}`;

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      className="shiny-heart"
      role="img"
      aria-label={title}
      focusable="false"
    >
      <defs>
        <linearGradient id={fillId} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="#ffb3d1" />
          <stop offset="42%" stopColor="#ff5d9e" />
          <stop offset="100%" stopColor="#d81e63" />
        </linearGradient>
        <radialGradient id={glossId} cx="0.3" cy="0.22" r="0.62">
          <stop offset="0%" stopColor="#ffffff" stopOpacity="0.92" />
          <stop offset="55%" stopColor="#ffffff" stopOpacity="0.14" />
          <stop offset="100%" stopColor="#ffffff" stopOpacity="0" />
        </radialGradient>
      </defs>
      <path
        d="M12 21.1c-.32 0-.64-.1-.9-.3C8.9 19.1 2.2 14 2.2 8.6 2.2 5.5 4.5 3.2 7.5 3.2c1.8 0 3.4.9 4.5 2.4 1.1-1.5 2.7-2.4 4.5-2.4 3 0 5.3 2.3 5.3 5.4 0 5.4-6.7 10.5-8.9 12.2-.26.2-.58.3-.9.3Z"
        fill={`url(#${fillId})`}
      />
      <path
        d="M12 21.1c-.32 0-.64-.1-.9-.3C8.9 19.1 2.2 14 2.2 8.6 2.2 5.5 4.5 3.2 7.5 3.2c1.8 0 3.4.9 4.5 2.4 1.1-1.5 2.7-2.4 4.5-2.4 3 0 5.3 2.3 5.3 5.4 0 5.4-6.7 10.5-8.9 12.2-.26.2-.58.3-.9.3Z"
        fill={`url(#${glossId})`}
      />
      <ellipse cx="8" cy="7.3" rx="1.6" ry="1.05" fill="#ffffff" opacity="0.88" transform="rotate(-28 8 7.3)" />
      <circle cx="10.4" cy="5.9" r="0.42" fill="#ffffff" opacity="0.75" />
    </svg>
  );
};
