import RequireAuth from "@/components/RequireAuth";

export default function RfpLayout({ children }: { children: React.ReactNode }) {
  return <RequireAuth>{children}</RequireAuth>;
}
