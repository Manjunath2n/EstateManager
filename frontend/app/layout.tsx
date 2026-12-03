import "./globals.css";
export const metadata = { title: "Estate Manager", description: "WhatsApp-native property desk for Indian landlords" };
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (<html lang="en"><body>{children}</body></html>);
}
