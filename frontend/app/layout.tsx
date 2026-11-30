import type { Metadata, Viewport } from "next";
import "@fontsource-variable/fraunces";
import "@fontsource-variable/source-sans-3";
import "./globals.css";
import { Header } from "@/components/Header";
import { Footer } from "@/components/Footer";

export const metadata: Metadata = {
  title: "Odyssey — Travel planning",
  description: "Plan trips that fit your time, budget, and pace. Destinations, routes, stays, and a day-by-day schedule.",
  applicationName: "Odyssey",
  openGraph: {
    type: "website",
    siteName: "Odyssey",
    title: "Odyssey — Travel planning",
    description: "Map out a trip that fits your time, budget, and pace.",
  },
};

export const viewport: Viewport = { themeColor: "#f8f4ed" };

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-paper antialiased">
        <div className="flex min-h-screen flex-col">
          <Header />
          <main className="flex-1">{children}</main>
          <Footer />
        </div>
      </body>
    </html>
  );
}
