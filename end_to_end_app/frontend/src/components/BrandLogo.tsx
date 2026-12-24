export function BrandLogo({ size = 40 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      aria-hidden="true"
    >
      <circle cx="32" cy="32" r="30" fill="#E6F4EC" stroke="#2F7D62" strokeWidth="2.5" />
      <path
        d="M25 18C18.5 18 14 23.5 14 31C14 38.5 18.5 45 24 45C27.5 45 29 42 29 38C29 34.8 26.8 33.8 26.8 31C26.8 28.2 29 27.2 29 24C29 20.5 27.5 18 25 18Z"
        fill="#2F7D62"
      />
      <path
        d="M39 18C45.5 18 50 23.5 50 31C50 38.5 45.5 45 40 45C36.5 45 35 42 35 38C35 34.8 37.2 33.8 37.2 31C37.2 28.2 35 27.2 35 24C35 20.5 36.5 18 39 18Z"
        fill="#0F4D3A"
      />
      <path
        d="M29 31H35M32 28V47"
        stroke="#0F4D3A"
        strokeWidth="2.2"
        strokeLinecap="round"
      />
    </svg>
  );
}
