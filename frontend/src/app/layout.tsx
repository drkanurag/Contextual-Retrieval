import type { Metadata, Viewport } from "next";
import { Inter, JetBrains_Mono } from "next/font/google";
import "./globals.css";
import { Providers } from "@/components/Providers";
import { AppShell } from "@/components/AppShell";

const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });
const mono = JetBrains_Mono({ subsets: ["latin"], variable: "--font-mono", display: "swap" });

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#fafaf9" },
    { media: "(prefers-color-scheme: dark)", color: "#0b0f17" },
  ],
};

export const metadata: Metadata = {
  title: {
    default: "ContextualRAG — Evidence-Grounded Contextual Retrieval Platform",
    template: "%s | ContextualRAG",
  },
  description:
    "Modular, security-hardened Contextual Retrieval AI platform featuring document-aware chunk enrichment, Contextual BM25, hybrid RRF, exact-excerpt citations, and reproducible ablation benchmarks.",
  applicationName: "ContextualRAG",
  openGraph: {
    type: "website",
    title: "ContextualRAG — Evidence-Grounded Contextual Retrieval Platform",
    description:
      "Answers that understand the context, not just the keywords. Built with pre-retrieval authorization, hybrid search, and verbatim citation verification.",
    siteName: "ContextualRAG",
  },
  twitter: {
    card: "summary_large_image",
    title: "ContextualRAG — Contextual Retrieval AI Platform",
    description:
      "Document-aware contextual enrichment, Contextual BM25, hybrid RRF, and exact-excerpt citation verification.",
  },
  robots: {
    index: true,
    follow: true,
  },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${inter.variable} ${mono.variable}`} suppressHydrationWarning>
      <body className="font-sans antialiased">
        <Providers>
          <AppShell>{children}</AppShell>
        </Providers>
      </body>
    </html>
  );
}
