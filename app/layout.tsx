import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "눈콕 - AI 시선 분석",
  description: "상세페이지 시선 흐름 분석 서비스",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="ko">
      <head>
        <link rel="stylesheet" as="style" crossOrigin="anonymous" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css" />
      </head>
      <body className="font-sans antialiased">
        {children}
      </body>
    </html>
  );
}
