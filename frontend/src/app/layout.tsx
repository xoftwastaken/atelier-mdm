import type { Metadata } from "next";
import "./globals.css";
import DialogManager from "@/components/DialogManager";
export const metadata: Metadata = {
  title: "ATELIER — коллекции и мастер-данные",
  description: "Коллекции, сообщество и управление мастер-данными организаций.",
};
export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="ru">
      <head>
        <link rel="stylesheet" href="/fonts/manrope.css" />
      </head>
      <body>
        {children}
        <DialogManager />
      </body>
    </html>
  );
}
