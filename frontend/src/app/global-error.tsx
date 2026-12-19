"use client";

export default function ErrorView({ retry }: { retry: () => void }) {
  return <html><body><main role="alert">RowVault could not display this view. <button onClick={retry}>Try again</button></main></body></html>;
}
