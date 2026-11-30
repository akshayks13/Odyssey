import Link from "next/link";
import { Wordmark } from "@/components/Wordmark";

export function Footer() {
  return (
    <footer className="border-t border-line bg-wash">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-6 sm:px-6 lg:px-8">
        <Link href="/"><Wordmark size="sm" /></Link>
        <nav aria-label="Footer" className="flex flex-wrap gap-4 text-sm text-muted">
          <Link className="hover:text-ink hover:underline" href="/#plan">Plan a trip</Link>
          <Link className="hover:text-ink hover:underline" href="/#how-it-works">How it works</Link>
          <Link className="hover:text-ink hover:underline" href="/trips">Saved trips</Link>
          <Link className="hover:text-ink hover:underline" href="/privacy">Privacy</Link>
        </nav>
      </div>
    </footer>
  );
}
