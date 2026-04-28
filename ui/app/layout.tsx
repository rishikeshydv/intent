import type { Metadata } from "next";
import { Space_Grotesk, IBM_Plex_Mono } from "next/font/google";
import "./globals.css";
import { Topbar } from "../components/topbar";
import { Footer } from "../components/footer";

const display = Space_Grotesk({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-display",
});

const mono = IBM_Plex_Mono({
  subsets: ["latin"],
  weight: ["400", "500"],
  variable: "--font-mono",
});

export const metadata: Metadata = {
  title: "Intent — From your inbox to a merged PR",
  description: "You validated on Lovable or v0. Now you have paying users and a dev who never talks to them. Intent reads your inbox and ships the PR.",
    icons: {
    icon: "/logo/favicon.ico",
  },
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={`${display.variable} ${mono.variable}`}>
      <body className="min-h-screen">
        <Topbar />
        <div className="mx-auto max-w-6xl px-5 pb-12">{children}</div>
        <Footer />
      </body>
    </html>
  );
}
