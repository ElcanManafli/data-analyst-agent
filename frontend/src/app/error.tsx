"use client";

export default function ErrorView({ retry }: { retry: () => void }) {
  return <main role="alert">RowVault could not display this view. <button onClick={retry}>Try again</button></main>;
}
