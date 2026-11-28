import type { Metadata } from "next";
import { DM_Sans, Fraunces, JetBrains_Mono } from "next/font/google";
import "./globals.css";

const body = DM_Sans({
  variable: "--app-font-body",
  subsets: ["latin"],
});

const display = Fraunces({
  variable: "--app-font-display",
  subsets: ["latin"],
});

const mono = JetBrains_Mono({
  variable: "--app-font-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Agentic AI Social Media Manager",
  description: "Monitor agents, schedules, comments, and analytics.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body
        className={`${body.variable} ${display.variable} ${mono.variable} antialiased`}
      >
        {children}
      </body>
    </html>
  );
}
