import type { Metadata } from "next";
import { siteUrl } from "@/lib/site";
import HomePlanner from "./HomePlanner";

const title = "Odyssey — AI Travel Itinerary Planner";
const description = "Turn a travel idea into an editable day-by-day itinerary with a route map, suggested stays, and an estimated budget.";
const image = siteUrl ? {
  url: `${siteUrl}/odyssey-social.jpg`,
  width: 1200,
  height: 630,
  alt: "Odyssey AI travel itinerary planner beside a view of Munnar’s tea hills",
} : undefined;

export const metadata: Metadata = {
  title,
  description,
  alternates: siteUrl ? { canonical: siteUrl } : undefined,
  openGraph: { type: "website", siteName: "Odyssey", title, description, url: siteUrl, images: image },
  twitter: { card: image ? "summary_large_image" : "summary", title, description, images: image },
};

export default function Page() {
  return <HomePlanner />;
}
