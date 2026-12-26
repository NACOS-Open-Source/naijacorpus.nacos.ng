import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "NaijaCorpus — NACOS National",
  description:
    "Open-source Nigerian languages, Pidgin and Nigerian English data-collection and cross-verification portal by NACOS National.",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-stone-50 text-stone-900 antialiased">
        {children}
      </body>
    </html>
  );
}
