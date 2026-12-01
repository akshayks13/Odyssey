"use client";

import { useRef, useState, type FormEvent } from "react";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { ArrowDown, ArrowRight, CalendarDays, MapPin, Route, Wallet } from "lucide-react";
import { Wordmark } from "@/components/Wordmark";
import { openSample, postJson, type QueuedRun } from "@/lib/api";
import munnar from "./munnar-tea-hills.webp";

const EXAMPLES = [
  { label: "Kerala with friends", prompt: "5 days in Kerala with 3 friends, around ₹40,000, nature and adventure at a relaxed pace" },
  { label: "Four days in Delhi", prompt: "From Chennai to Delhi for 4 days, budget ₹50,000, food and culture" },
  { label: "A slow beach trip", prompt: "4-day Kerala trip for 2, by train, budget ₹35,000, beach and slow mornings" },
];

const FEATURES = [
  {
    icon: MapPin,
    title: "Places that match you",
    description: "Find cities and stops around what you like, from tea gardens and beaches to food and culture.",
  },
  {
    icon: Route,
    title: "A sensible route",
    description: "See how your stops fit together by road, rail, or air. Say “by train” if you already know how you want to travel.",
  },
  {
    icon: Wallet,
    title: "An itemised budget",
    description: "Compare estimated stays, meals, transport, and activities with your budget. Missing prices are listed separately.",
  },
  {
    icon: CalendarDays,
    title: "A day-by-day plan",
    description: "Review timed activities, meals, and overnight stays. Filter the map by day to see where your stops are.",
  },
];

const STEPS = [
  {
    title: "Describe the trip",
    description: "Tell Odyssey where you want to go, how long you have, who’s coming, and what you care about.",
  },
  {
    title: "Review the plan",
    description: "Look through destinations, routes, suggested stays, and costs alongside your daily itinerary.",
  },
  {
    title: "Change it as you go",
    description: "Ask for a lighter day, pin a must-visit stop, or swap it for an alternative. Earlier revisions stay available.",
  },
];

export default function Home() {
  const router = useRouter();
  const prompt = useRef<HTMLTextAreaElement>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function navigate(start: () => Promise<string>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      router.push(`/plan/${await start()}`);
    } catch (error) {
      setError((error as Error).message);
      setBusy(false);
    }
  }

  function onSearch(event: FormEvent) {
    event.preventDefault();
    if (message.trim()) void navigate(async () => {
      const run = await postJson<QueuedRun>("/api/plan", { message: message.trim() });
      return run.thread_id;
    });
  }

  return (
    <div className="bg-paper">
      <section id="plan" aria-labelledby="odyssey-heading" className="odyssey-hero relative isolate px-4 py-10 sm:px-6 sm:py-16">
        <div className="mx-auto grid max-w-6xl items-center gap-8 lg:grid-cols-[1fr_0.86fr] lg:gap-12">
          <div className="min-w-0">
            <h1 id="odyssey-heading">
              <Wordmark size="lg" className="sm:text-[5.25rem]" />
            </h1>
            <p className="mt-5 max-w-lg text-pretty text-lg leading-relaxed text-muted sm:text-xl">
              Plan a trip around your time, budget, and pace. Get a route, suggested stays, and a day-by-day itinerary.
            </p>
            <form onSubmit={onSearch} aria-busy={busy}
              className="mt-8 rounded-search border border-line bg-white p-4 text-left shadow-search transition-shadow focus-within:border-brand-primary/50 focus-within:shadow-search-hover sm:p-5">
              <label htmlFor="trip-prompt" className="flex items-center gap-2 text-sm font-semibold text-brand-primary">
                <MapPin className="h-4 w-4" aria-hidden /> Describe your trip
              </label>
              <textarea ref={prompt} id="trip-prompt" value={message} onChange={(event) => setMessage(event.target.value)}
                maxLength={2000} rows={3}
                placeholder="Two relaxed days based in Munnar, with tea estates and plenty of time outdoors…"
                className="mt-2 block min-h-24 w-full resize-y rounded-lg bg-paper/60 p-3 text-base text-ink placeholder:text-muted" />
              <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
                <button type="button" onClick={() => void navigate(openSample)} disabled={busy}
                  className="rounded text-sm font-semibold text-brand-primary hover:underline disabled:opacity-60">See a sample trip</button>
                <button type="submit" disabled={busy || !message.trim()}
                  className="inline-flex items-center gap-2 rounded-full bg-brand-primary px-5 py-2.5 text-sm font-semibold text-white hover:bg-brand-hover disabled:opacity-50">
                  {busy ? "Opening…" : "Plan trip"}<ArrowRight className="h-4 w-4" aria-hidden />
                </button>
              </div>
            </form>
            {error && <p role="alert" className="mt-3 text-sm text-brand-clay">{error}</p>}
            <div className="mt-5 flex flex-wrap items-center gap-2" aria-label="Example trips">
              <span className="mr-1 text-sm font-medium text-muted">Try an example</span>
              {EXAMPLES.map(({ label, prompt: example }) => (
                <button key={label} type="button" disabled={busy} onClick={() => {
                  setMessage(example);
                  prompt.current?.focus();
                }} className="rounded-full border bg-white/80 px-3.5 py-1.5 text-sm text-muted transition-colors hover:border-brand-primary hover:text-brand-primary disabled:opacity-50">
                  {label}
                </button>
              ))}
            </div>
            <a href="#features" className="mt-7 inline-flex items-center gap-2 rounded text-sm font-semibold text-brand-primary hover:underline">
              Explore what you get <ArrowDown className="h-4 w-4" aria-hidden />
            </a>
          </div>
          <figure className="relative isolate min-h-56 overflow-hidden rounded-3xl bg-brand-hover shadow-card ring-1 ring-ink/10 sm:min-h-72 lg:min-h-[32rem] lg:self-stretch">
            <Image src={munnar} alt="Illustration of a road through the tea hills of Munnar" fill sizes="(min-width: 1024px) 490px, 95vw" unoptimized fetchPriority="high" className="object-cover object-[66%_center]" />
            <figcaption className="absolute inset-x-0 bottom-0 flex items-center gap-2 bg-gradient-to-t from-black/80 to-transparent px-5 pb-4 pt-10 text-sm font-semibold text-white">
              <MapPin className="h-4 w-4" aria-hidden /> Munnar, Kerala
            </figcaption>
          </figure>
        </div>
      </section>

      <section id="features" aria-labelledby="features-heading" className="border-y border-line bg-wash">
        <div className="mx-auto max-w-6xl px-4 py-14 sm:px-6 sm:py-20">
          <div className="mb-8 text-center sm:mb-10">
            <h2 id="features-heading" className="font-display text-3xl font-semibold tracking-tight text-ink sm:text-4xl">What you get</h2>
            <p className="mx-auto mt-3 max-w-xl text-balance text-lg text-muted">The places, travel, stays, and costs you need to review your trip in one place.</p>
          </div>
          <div className="grid gap-4 sm:grid-cols-2 sm:gap-5 lg:grid-cols-4">
            {FEATURES.map(({ icon: Icon, title, description }) => (
              <article key={title} className="rounded-2xl border border-line bg-white p-6 shadow-sm transition-shadow hover:shadow-card">
                <span className="inline-flex rounded-xl bg-selected p-3 text-brand-primary">
                  <Icon className="h-6 w-6" aria-hidden />
                </span>
                <h3 className="mt-4 text-xl font-semibold leading-snug text-ink">{title}</h3>
                <p className="mt-2 leading-relaxed text-muted">{description}</p>
              </article>
            ))}
          </div>
        </div>
      </section>

      <section id="how-it-works" aria-labelledby="how-heading" className="mx-auto max-w-6xl px-4 pb-14 pt-16 sm:px-6 sm:pb-20 sm:pt-24">
        <div className="text-center">
          <h2 id="how-heading" className="font-display text-3xl font-semibold tracking-tight text-ink sm:text-4xl">How it works</h2>
          <p className="mt-3 text-lg text-muted">From a trip idea to a plan you can adjust.</p>
        </div>
        <ol className="relative mt-9 grid gap-7 before:absolute before:left-[16%] before:right-[16%] before:top-6 before:hidden before:border-t before:border-dashed before:border-brand-primary/40 sm:mt-10 md:grid-cols-3 md:gap-9 md:before:block">
          {STEPS.map(({ title, description }, index) => (
            <li key={title} className="relative flex items-start gap-4 md:flex-col md:items-center md:text-center">
              <span aria-hidden="true" className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-brand-primary font-display text-xl font-semibold text-white">
                {index + 1}
              </span>
              <div className="max-w-sm">
                <h3 className="text-xl font-semibold text-ink">{title}</h3>
                <p className="mt-1.5 leading-relaxed text-muted">{description}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <section aria-labelledby="start-heading" className="mx-auto max-w-6xl px-4 pb-14 sm:px-6 sm:pb-20">
        <div className="flex flex-wrap items-center justify-between gap-5 rounded-3xl bg-brand-hover p-7 text-white shadow-card sm:p-10 lg:px-12">
          <div>
            <h2 id="start-heading" className="text-balance font-display text-3xl font-semibold tracking-tight sm:text-4xl">Ready when you are</h2>
            <p className="mt-3 max-w-xl text-lg leading-relaxed text-white/85">
              Start with an idea, a budget, or a place you’ve always wanted to visit.
            </p>
          </div>
          <a href="#plan" className="inline-flex items-center gap-2 rounded-full bg-paper px-5 py-2.5 font-semibold text-brand-hover hover:bg-white focus-visible:outline-white">
            Start planning <ArrowRight className="h-4 w-4" aria-hidden />
          </a>
        </div>
      </section>
    </div>
  );
}
