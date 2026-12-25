import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "CareGuide Document Intelligence | AI Invoice & Ledger Platform",
  description:
    "AI-Powered Document Intelligence System for multi-format OCR, structured JSON extraction, financial validation, cross-verification, and hybrid semantic search.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased selection:bg-indigo-100 selection:text-indigo-900">
        {children}
      </body>
    </html>
  );
}
