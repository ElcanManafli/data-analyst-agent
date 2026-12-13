type RowVaultMarkProps = {
  className?: string;
};

export function RowVaultMark({ className }: RowVaultMarkProps) {
  return (
    <svg
      aria-hidden="true"
      className={className}
      viewBox="0 0 32 32"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
    >
      <rect x="4.75" y="4.75" width="22.5" height="22.5" rx="2.25" stroke="currentColor" strokeWidth="1.75" />
      <path d="M10 12h12M10 16h12M10 20h12" stroke="currentColor" strokeWidth="1.75" strokeLinecap="square" />
    </svg>
  );
}
